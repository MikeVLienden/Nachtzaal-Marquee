"""Private, size-bounded (compressed bytes), read-through cache for artwork only.

Each filename is SHA-256 over opaque account identity, origin, revision and transform.
Neither media, URLs, titles, identities nor authorization headers are stored. No third-party
cache service; a cache failure cannot make playback unavailable. An image is committed by
rename only after receiving and validating its complete body. Disk LRU is access-ordered;
flock serializes pruning/writes across app instances, in-process futures coalesce requests.
"""

from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from functools import lru_cache
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
import urllib.error

MIB = 1024 * 1024
MAX_IMAGE = 12 * MIB


def digest(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def scope_for(client):
    # Plex tokens may represent different users on exactly the same origin. Jellyfin
    # also gets isolated on re-login/token rotation, not merely by server address.
    return digest('marquee-image-v1', client.art_provider, client.base, client.uid, client.token)


def image_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data[4:8] == b'ftyp' and data[8:12] in (b'avif', b'avis'):
        return 'image/avif'
    return ''


@lru_cache(maxsize=1)
def renderable_mimes():
    """Never negotiate an image format the installed Qt build can't display."""
    from PySide6.QtGui import QImageReader

    formats = {bytes(f).lower() for f in QImageReader.supportedImageFormats()}
    return tuple('image/' + f for f in ('avif', 'webp', 'jpeg', 'png', 'gif') if f.encode() in formats)


def renderable(data, mime):
    """Validate one frame in the same decoder stack as QML, outside the UI thread."""
    if mime not in renderable_mimes():
        return False
    from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
    from PySide6.QtGui import QImageReader

    buf = QBuffer()
    buf.setData(data)
    if not buf.open(QIODevice.ReadOnly):
        return False
    reader = QImageReader(buf, mime.split('/', 1)[1].encode())
    size = reader.size()
    if size.isEmpty() or max(size.width(), size.height()) > 32768 or size.width() * size.height() > 40_000_000:
        return False
    if max(size.width(), size.height()) > 256:
        reader.setScaledSize(size.scaled(QSize(256, 256), Qt.KeepAspectRatio).expandedTo(QSize(1, 1)))
    return not reader.read().isNull()


@dataclass(frozen=True)
class Entry:
    data: bytes
    mime: str
    etag: str
    until: float
    ttl: float
    presentation_ok: bool = False  # RAM-only pixels may remain displayed; never for no-store


def policy(header, default):
    fields = [x.strip().lower() for x in header.split(',')]
    if 'no-store' in fields:
        return None
    if 'no-cache' in fields or any(x.startswith('no-cache=') for x in fields):
        return 0
    for f in fields:
        m = re.fullmatch(r'max-age\s*=\s*"?(\d{1,12})"?', f)
        if m:
            return min(default, int(m[1]))
    return default


class ArtworkCache:
    def __init__(
        self, directory, *, ram=96 * MIB, disk=512 * MIB, ram_count=512, disk_count=4096, ttl=86400, clock=time.time
    ):
        # Register Qt image plugins on the owner thread, before HTTP workers start.
        self.accept = ','.join(renderable_mimes())
        self.directory = Path(directory)
        self.ram, self.disk = ram, disk
        self.ram_count, self.disk_count = ram_count, disk_count
        self.ttl, self.clock = ttl, clock
        self._lock = threading.RLock()
        self._memory = OrderedDict()
        self._size = 0
        self._futures = {}
        self._misses = OrderedDict()  # absent images, RAM only; never cache authentication/errors
        self._ondisk = False
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            s = self.directory.lstat()
            self._ondisk = stat.S_ISDIR(s.st_mode) and not (s.st_mode & 0o077) and s.st_uid == os.getuid()
        except OSError:
            pass  # private disk unavailable: RAM cache still works

    def _read_disk(self, key):
        if not self._ondisk:
            return None
        p = self.directory / (key + '.art')
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as f:
                s = os.fstat(fd)
                if (
                    not stat.S_ISREG(s.st_mode)
                    or s.st_mode & 0o077
                    or s.st_uid != os.getuid()
                    or s.st_size > MAX_IMAGE + 1024
                ):
                    return None
                header = f.readline(1024)
                if not header.endswith(b'\n'):
                    return None
                fields = json.loads(header)
                if not isinstance(fields, list) or len(fields) not in (5, 6):
                    return None
                mime, etag, until, ttl, size = fields[:5]
                data = f.read(MAX_IMAGE + 1)
                if len(data) != size or image_type(data) != mime or mime not in renderable_mimes():
                    return None
                # With a legacy five-field entry, verify that its original bytes render.
                # New entries were decoded before committing: verify their byte integrity.
                if len(fields) == 5:
                    if not renderable(data, mime):
                        return None
                elif hashlib.sha256(data).hexdigest() != fields[5]:
                    return None
                if not isinstance(etag, str) or not all(isinstance(t, (float, int)) for t in (until, ttl)):
                    return None
            os.utime(p, follow_symlinks=False)
            return Entry(data, mime, etag, until, ttl)
        except (OSError, ValueError, TypeError):
            return None

    def _write_disk(self, key, e):
        if not self._ondisk:
            return
        header = (
            json.dumps(
                [e.mime, e.etag, e.until, e.ttl, len(e.data), hashlib.sha256(e.data).hexdigest()], separators=(',', ':')
            ).encode()
            + b'\n'
        )
        size = len(header) + len(e.data)
        if size > self.disk or not self.disk_count:
            return
        p = self.directory / (key + '.art')
        lockpath = self.directory / '.lock'
        try:
            with os.fdopen(os.open(lockpath, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'wb') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                # A crash can strand a partial file; no writer can own one while we hold this lock.
                for tmp in self.directory.glob('.image-*'):
                    tmp.unlink(missing_ok=True)
                files = []
                for path in self.directory.glob('*.art'):
                    if path == p:
                        continue
                    s = path.lstat()
                    if stat.S_ISREG(s.st_mode):
                        files.append((s.st_mtime_ns, s.st_size, path))
                total = sum(x[1] for x in files) + size
                count = len(files) + 1
                if total > self.disk or count > self.disk_count:
                    for _, n, path in sorted(files):
                        path.unlink(missing_ok=True)
                        total -= n
                        count -= 1
                        if total <= self.disk and count <= self.disk_count:
                            break
                fd, name = tempfile.mkstemp(prefix='.image-', dir=self.directory)
                try:
                    with os.fdopen(fd, 'wb') as f:
                        f.write(header)
                        f.write(e.data)
                    os.replace(name, p)
                finally:
                    Path(name).unlink(missing_ok=True)
        except OSError:
            pass

    def _remove(self, key):
        with self._lock:
            old = self._memory.pop(key, None)
            if old:
                self._size -= len(old.data)
        if self._ondisk:
            try:
                (self.directory / (key + '.art')).unlink(missing_ok=True)
            except OSError:
                pass

    def _remember(self, key, e):
        with self._lock:
            if key in self._memory:
                self._size -= len(self._memory.pop(key).data)
            if len(e.data) <= self.ram and self.ram_count:
                self._memory[key] = e
                self._size += len(e.data)
            while self._size > self.ram or len(self._memory) > self.ram_count:
                self._size -= len(self._memory.popitem(last=False)[1].data)

    def get(self, client, scope, path, params):
        key = digest(scope, path, sorted(params.items()))
        now = self.clock()
        with self._lock:
            missing = self._misses.get(key)
            if missing:
                if missing[1] > now:
                    self._misses.move_to_end(key)
                    raise urllib.error.HTTPError('', missing[0], 'Afbeelding niet gevonden.', {}, None)
                self._misses.pop(key, None)
            old = self._memory.get(key)
            if old and old.until > now:
                self._memory.move_to_end(key)
                if self._ondisk:
                    try:
                        os.utime(self.directory / (key + '.art'), follow_symlinks=False)
                    except OSError:
                        pass
                return old
            wait = self._futures.get(key)
            leader = wait is None
            if leader:
                wait = self._futures[key] = Future()
        if not leader:
            return wait.result()
        try:
            old = old or self._read_disk(key)
            # Private local artwork library, opt-in and limited to revisioned Plex files.
            # A different revision or account still uses a different cache key.
            revisioned = (
                os.environ.get('NACHTZAAL_PLEX_KEEP_VERSIONED_ART') == '1'
                and client.art_provider == 'plex'
                and not params
                and re.fullmatch(r'/library/metadata/[0-9]+/(?:thumb|art)/[0-9]+', path)
            )
            # no-store responses are never committed. A zero-TTL disk entry still
            # carries its fetch timestamp; do not extend it on repeated launches.
            local_hit = revisioned and old and old.ttl == 0 and 0 <= now - old.until < 7 * 86400
            if old and (old.until > now or local_hit):
                e = old
                if local_hit:
                    e = Entry(old.data, old.mime, old.etag, old.until + 7 * 86400, old.ttl, True)
                self._remember(key, e)
            else:
                headers = {'Accept': self.accept}
                if old and old.etag:
                    headers['If-None-Match'] = old.etag
                try:
                    with client.request(path, params, headers=headers, timeout=16) as r:
                        if r.status != 200:
                            raise ValueError('Onvolledige afbeelding ontvangen.')
                        n = r.headers.get('Content-Length')
                        if n is not None and (not n.isdecimal() or int(n) > MAX_IMAGE):
                            raise ValueError('Afbeelding te groot.')
                        data = r.read(MAX_IMAGE + 1)
                        if len(data) > MAX_IMAGE or (n is not None and len(data) != int(n)):
                            raise ValueError('Ongeldige afbeeldingslengte.')
                        mime = image_type(data)
                        reported = r.headers.get_content_type().lower()
                        if (
                            not mime
                            or reported
                            not in (mime, 'application/octet-stream', 'image/jpg' if mime == 'image/jpeg' else mime)
                            or not renderable(data, mime)
                        ):
                            raise ValueError('Ongeldig afbeeldingsformaat.')
                        etag = r.headers.get('ETag', '')
                        # Validators are opaque. Reject oversized/unusual and authorization-derived values.
                        if not re.fullmatch(r'(?:W/)?"[A-Za-z0-9._:/+\-=]{1,180}"', etag) or (
                            client.token and client.token in etag
                        ):
                            etag = ''
                        ttl = policy(r.headers.get('Cache-Control', ''), self.ttl)
                except urllib.error.HTTPError as ex:
                    if ex.code == 304 and old and old.etag:
                        with ex:
                            ttl = (
                                policy(ex.headers['Cache-Control'], self.ttl)
                                if 'Cache-Control' in ex.headers
                                else old.ttl
                            )
                        data, mime, etag = old.data, old.mime, old.etag
                    else:
                        if ex.code in (401, 403, 404, 410):
                            self._remove(key)
                        if ex.code in (404, 410) and policy(ex.headers.get('Cache-Control', ''), 120) not in (0, None):
                            with self._lock:
                                self._misses[key] = (ex.code, now + policy(ex.headers.get('Cache-Control', ''), 120))
                                while len(self._misses) > 256:
                                    self._misses.popitem(last=False)
                        ex.close()
                        raise
                e = Entry(data, mime, etag, self.clock() + (ttl or 0), ttl or 0, ttl == 0)
                if ttl is not None:
                    self._write_disk(key, e)
                    self._remember(key, e)
                else:
                    self._remove(key)
            wait.set_result(e)
            return e
        except BaseException as ex:
            wait.set_exception(ex)
            raise
        finally:
            with self._lock:
                self._futures.pop(key, None)


_shared_lock = threading.Lock()
_shared = {}


def shared_cache():
    root = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'marquee-beelink' / 'art-v1'
    with _shared_lock:
        if root not in _shared:
            _shared[root] = ArtworkCache(root)
        return _shared[root]
