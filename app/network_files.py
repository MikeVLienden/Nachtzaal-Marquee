"""Experimental, read-only network file catalogue and private HTTP range relay."""

import contextlib
import hashlib
import mimetypes
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath

from . import beta_log
from .diagnostics import failure_category
from .i18n import UserMessage
from .smb_transport import SmbTransport, component, smb_config

PREFIX = {'plex': 'p_', 'jellyfin': 'j_', 'smb': 's_', 'nfs': 'n_'}
NETWORK = frozenset(('smb', 'nfs'))
MOVIES = frozenset(('.mkv', '.mp4', '.m4v', '.avi', '.mov', '.ts', '.m2ts', '.webm', '.mpg', '.mpeg', '.wmv'))
AUDIO = frozenset(('.mka', '.wav', '.flac', '.ac3', '.eac3', '.dts', '.thd', '.truehd', '.aac', '.mp3'))
ART = frozenset(('.jpg', '.jpeg', '.png', '.webp'))
EP = re.compile(r'(?i)^(.*?)(?<![^\W_])S([0-9]{1,3})[ ._-]*E([0-9]{1,4})(.*)$')
YEAR = re.compile(r'(?i)^(.*?)(?:\s+\((19\d{2}|20\d{2})\)|\s+(19\d{2}|20\d{2}))$')
MAX_DIRS, MAX_ENTRIES, MAX_DEPTH = 1000, 20000, 8
MAX_NFO, MAX_ART = 256 * 1024, 8 * 1024 * 1024
MAX_SCAN_SECONDS = 60


def provider_for(id):
    return next((kind for kind, prefix in PREFIX.items() if isinstance(id, str) and id.startswith(prefix)), '')


def config_for(kind, data):
    if not isinstance(data, dict):
        raise ValueError('Invalid network settings')
    if kind == 'smb':
        return smb_config(
            data.get('url', ''), data.get('user', ''), data.get('password', ''), data.get('protocol', 'auto')
        )
    if kind == 'nfs':
        from .nfs_transport import nfs_config

        return nfs_config(data.get('url', ''), data.get('protocol', 'auto'))
    raise ValueError('Invalid network provider')


def transport_for(kind, config):
    # Constructors only validate configuration/load a local library. Native
    # network I/O starts on listdir/open in a worker.
    if kind == 'smb':
        return SmbTransport(config)
    if kind == 'nfs':
        from .nfs_transport import NfsTransport

        return NfsTransport(config)
    raise ValueError('Invalid network provider')


@contextlib.contextmanager
def logged(kind, operation):
    start = time.monotonic()
    try:
        yield
    except Exception as error:
        category, _ = failure_category(error)
        beta_log.emit(
            'provider.request',
            provider=kind,
            operation=operation,
            result='user' if isinstance(error, UserMessage) else category,
            ms=round((time.monotonic() - start) * 1000),
        )
        raise
    else:
        beta_log.emit(
            'provider.request',
            provider=kind,
            operation=operation,
            result='ok',
            ms=round((time.monotonic() - start) * 1000),
        )


def range_bounds(value, size):
    if not value:
        return 0, size - 1, False
    m = re.fullmatch(r'bytes=([0-9]{0,20})-([0-9]{0,20})', value)
    if not m or not size:
        raise ValueError('Unsupported HTTP range')
    lo, hi = m.groups()
    if not lo:
        if not hi or not int(hi):
            raise ValueError('Invalid suffix range')
        return max(0, size - int(hi)), size - 1, True
    start, end = int(lo), min(size - 1, int(hi)) if hi else size - 1
    if start >= size or end < start:
        raise ValueError('Unsatisfiable range')
    return start, end, True


def clean_title(value):
    return ' '.join(re.sub(r'[._]+', ' ', value).strip(' -._').split())[:240]


def movie_title(stem):
    title = clean_title(stem)
    match = YEAR.fullmatch(title)
    if match and (prefix := match[1].strip(' ([-')):
        return prefix, int(match[2] or match[3])
    return title, 0


class NetworkCatalogue:
    """Only indexed paths may be resolved into relay URLs; no remote writes."""

    def __init__(self, kind, config, folder, *, factory=transport_for, metadata=None):
        self.kind = kind
        self.config = config_for(kind, config)
        self.transport = factory(kind, self.config)
        self.metadata_config = dict(metadata or {})
        self.c = self
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.discarded = False
        digest = hashlib.sha256((kind + '\0' + self.config['url']).encode()).hexdigest()[:20]
        # Cache filename is compatible with the account cleanup code; live file
        # paths are deliberately NOT persisted or trusted after restart.
        self.path = folder / ('catalog-' + digest + '.json')
        self.metadata_path = folder / ('metadata-' + digest + '.json')
        self.snap = {}
        self._rows, self._paths, self._children, self._parents = {}, {}, {}, {}
        self.live_art = frozenset()
        self._enricher = None
        self._metadata_generation = 0
        self.playback_active = threading.Event()
        self._scan_partial = False
        self._scan_deferred = False
        self._truncated_dirs = set()

    def check(self):
        with logged(self.kind, 'login'):
            self.transport.listdir(())

    def discard(self, *, remove_cache=True):
        with self.lock:
            self.discarded = True
            self.snap = {}
            self._rows, self._paths, self._children, self._parents = {}, {}, {}, {}
            if self._enricher and remove_cache:
                self._enricher.discard()
            self._enricher = None
        self.transport.close()
        if remove_cache:
            self.path.unlink(missing_ok=True)
            self.metadata_path.unlink(missing_ok=True)

    def set_metadata(self, values):
        with self.lock:
            self._metadata_generation += 1
            self.metadata_config = dict(values)
            if self._enricher:
                self._enricher.discard()
            self._enricher = None
            self.snap = {}
            self.metadata_path.unlink(missing_ok=True)

    def _id(self, key, parts):
        return hashlib.sha256(
            (self.kind + '\0' + self.config['url'] + '\0' + key + '\0' + '/'.join(parts)).encode()
        ).hexdigest()[:32]

    def _walk(self):
        pending = [()]
        visited, count = 0, 0
        deadline = time.monotonic() + MAX_SCAN_SECONDS
        while pending:
            if self.discarded or self.playback_active.is_set():
                self._scan_deferred = True
                return
            if visited >= MAX_DIRS or time.monotonic() >= deadline:
                self._scan_partial = True
                return
            directory = pending.pop()
            visited += 1
            dirs, files = [], []
            for name, folder in self.transport.listdir(directory):
                try:
                    name = component(name)
                except UserMessage:
                    continue
                count += 1
                if count > MAX_ENTRIES:
                    self._scan_partial = True
                    self._truncated_dirs.add(directory)
                    break
                # Depth is an intentional fixed browse boundary, just like
                # skipping hidden folders. It is not a transient scan failure.
                if folder and len(directory) < MAX_DEPTH and not name.startswith('.'):
                    dirs.append(directory + (name,))
                elif not folder and not name.startswith('.'):
                    files.append(name)
            pending.extend(sorted(dirs, reverse=True))
            yield directory, sorted(set(files))
            if count > MAX_ENTRIES:
                return

    def _nfo(self, directory, by_name, candidates, kind):
        from .smb_metadata import local_metadata

        for filename in candidates:
            actual = by_name.get(filename.casefold())
            if not actual:
                continue
            try:
                with self.transport.open(directory + (actual,)) as handle:
                    if not 0 < handle.size <= MAX_NFO:
                        continue
                    data = bytearray()
                    while len(data) < handle.size:
                        chunk = handle.read(min(handle.size - len(data), 65536))
                        if not chunk:
                            break
                        data.extend(chunk)
                if len(data) == handle.size:
                    result = local_metadata(bytes(data), kind)
                    if result:
                        return result
            except (OSError, ValueError):
                continue
        return {}

    def refresh(self, *, wait_for_initial=False):
        if not self.refresh_lock.acquire(blocking=wait_for_initial):
            return
        try:
            if self.discarded or self.playback_active.is_set() or (wait_for_initial and self.snap):
                return
            with logged(self.kind, 'library'):
                self._refresh()
            return None if self._scan_deferred else not self._scan_partial
        finally:
            self.refresh_lock.release()

    def _refresh(self):
        self._scan_partial = False
        self._scan_deferred = False
        self._truncated_dirs = set()
        scan = getattr(self.transport, 'scan', contextlib.nullcontext)
        with scan():
            directories = dict(self._walk())
        if self.discarded or self.playback_active.is_set() or self._scan_deferred:
            self._scan_deferred = True
            return
        deadline = time.monotonic() + MAX_SCAN_SECONDS
        file_index = {directory: {f.casefold(): f for f in files} for directory, files in directories.items()}
        video_count = {
            directory: sum(PurePosixPath(f).suffix.casefold() in MOVIES for f in files)
            for directory, files in directories.items()
        }
        art_index = {
            directory: {f.casefold(): f for f in files if PurePosixPath(f).suffix.casefold() in ART}
            for directory, files in directories.items()
        }
        with self.lock:
            old_rows = dict(self._rows)
            metadata = dict(self.metadata_config)
            generation = self._metadata_generation
        from .smb_metadata import OmdbMetadata

        with self.lock:
            if self.discarded or generation != self._metadata_generation:
                return
            enricher = self._enricher = OmdbMetadata(
                metadata.get('key', '') if metadata.get('provider') == 'omdb' else '', self.metadata_path
            )
        rows, paths, children, parents = {}, {}, {}, {}

        def add(
            kind,
            key,
            parts,
            title,
            *,
            season=0,
            episode=0,
            series_title='',
            meta=None,
            video=None,
            directory=(),
            stem='',
        ):
            rid = self._id(key, parts)
            # A bounded or partial scan cannot establish parent completion.
            previous = old_rows.get(rid, {}) if kind in ('Movie', 'Episode') else {}
            row = dict(
                id=PREFIX[self.kind] + rid,
                src=self.kind,
                type=kind,
                title=clean_title(title),
                sub='',
                overview='',
                year=0,
                genres=[],
                scores={},
                guids=[],
                available=True,
                played=previous.get('played', False),
                progress=previous.get('progress', 0),
                ticks=previous.get('ticks', '0'),
                rating=0,
                added=0,
                season=season,
                episode=episode,
                seriesTitle=series_title,
                episodeCode=f'S{season} \u00b7 E{episode}' if kind == 'Episode' else '',
                imgId=rid,
                backdropId=rid,
                posterVersion='',
                backdropVersion='',
            )
            row.update(meta or {})
            skip_lookup = row.pop('_no_lookup', False)
            if kind in ('Movie', 'Series') and not skip_lookup:
                row = enricher.enrich(row)
            row['sub'] = (
                row['episodeCode'] + ('   ' + series_title if series_title else '')
                if kind == 'Episode'
                else str(row['year'])
                if row.get('year')
                else ''
            )
            rows[rid] = row
            if video:
                paths[('play', rid)] = video
            lookup = art_index.get(directory, {})
            shared_art = kind in ('Series', 'Season') or (
                kind == 'Movie' and directory not in self._truncated_dirs and video_count.get(directory) == 1
            )
            for role, labels in (
                ('poster', (stem + '-poster', stem) + (('poster', 'folder') if shared_art else ())),
                ('backdrop', (stem + '-fanart',) + (('fanart', 'backdrop') if shared_art else ())),
            ):
                names = [name + ext for name in labels if name for ext in ('.jpg', '.jpeg', '.png', '.webp')]
                image = next((lookup[name.casefold()] for name in names if name.casefold() in lookup), '')
                if image:
                    paths[(role, rid)] = directory + (image,)
            return rid

        library = []
        completed_dirs = set()
        for directory, files in directories.items():
            if self.playback_active.is_set():
                self._scan_deferred = True
                return
            if time.monotonic() >= deadline:
                self._scan_partial = True
                break
            for filename in files:
                suffix = PurePosixPath(filename).suffix.casefold()
                if suffix not in MOVIES | AUDIO:
                    continue
                if self.discarded or generation != self._metadata_generation:
                    return
                if self.playback_active.is_set():
                    self._scan_deferred = True
                    return
                if time.monotonic() >= deadline:
                    self._scan_partial = True
                    break
                path = directory + (filename,)
                stem = PurePosixPath(filename).stem
                match = EP.match(stem)
                if match and suffix in MOVIES:
                    series, season, episode, episode_title = match.groups()
                    season, episode = int(season), int(episode)
                    show_dir = next(
                        (
                            directory[:i]
                            for i in range(len(directory), 0, -1)
                            if 'tvshow.nfo' in file_index.get(directory[:i], {})
                        ),
                        directory[:-1]
                        if directory and re.fullmatch(r'(?i)season[ ._-]*\d+', directory[-1])
                        else directory,
                    )
                    series_title = clean_title(series) or clean_title(show_dir[-1] if show_dir else 'Series')
                    show_key = show_dir + (series_title.casefold(),)
                    sid = self._id('series', show_key)
                    if sid not in rows:
                        sid = add(
                            'Series',
                            'series',
                            show_key,
                            series_title,
                            meta=self._nfo(show_dir, file_index.get(show_dir, {}), ('tvshow.nfo',), 'Series'),
                            directory=show_dir,
                            stem=series_title,
                        )
                        library.append(sid)
                    season_key = show_key + (str(season),)
                    snid = self._id('season', season_key)
                    if snid not in rows:
                        snid = add(
                            'Season',
                            'season',
                            season_key,
                            'Season ' + str(season),
                            season=season,
                            series_title=series_title,
                            directory=directory,
                        )
                        children.setdefault(sid, []).append(snid)
                    rid = add(
                        'Episode',
                        'episode',
                        path,
                        clean_title(episode_title) or f'Episode {episode}',
                        season=season,
                        episode=episode,
                        series_title=rows[sid]['title'],
                        video=path,
                        meta=self._nfo(directory, file_index[directory], (stem + '.nfo',), 'Episode'),
                        directory=directory,
                        stem=stem,
                    )
                    children.setdefault(snid, []).append(rid)
                    parents[rid] = (sid, snid)
                    rows[rid]['seriesImgId'] = sid
                    if ('poster', rid) not in paths and ('poster', sid) in paths:
                        paths[('poster', rid)] = paths[('poster', sid)]
                else:
                    # Audio-only technical clips can also be exercised in the
                    # native player; metadata is intentionally not guessed for them.
                    meta = (
                        self._nfo(
                            directory,
                            file_index[directory],
                            (stem + '.nfo',)
                            + (
                                ('movie.nfo',)
                                if directory not in self._truncated_dirs and video_count[directory] == 1
                                else ()
                            ),
                            'Movie',
                        )
                        if suffix in MOVIES
                        else {}
                    )
                    title, year = movie_title(stem)
                    if year and 'year' not in meta:
                        meta['year'] = year
                    if suffix in AUDIO:
                        meta['_no_lookup'] = True
                    rid = add('Movie', 'movie', path, title, meta=meta, video=path, directory=directory, stem=stem)
                    library.append(rid)
            else:
                if directory not in self._truncated_dirs:
                    completed_dirs.add(directory)
        for group in children.values():
            group.sort(key=lambda i: (rows[i]['season'], rows[i]['episode'], rows[i]['title'].casefold(), i))
        with self.lock:
            if (
                not self.discarded
                and generation == self._metadata_generation
                and not self.playback_active.is_set()
                and not self._scan_deferred
                and (
                    not self._scan_partial
                    or not self.snap
                    or (
                        self.snap.get('partial')
                        and all(
                            (role, rid) in paths or old_path[:-1] in completed_dirs
                            for (role, rid), old_path in self._paths.items()
                            if role == 'play'
                        )
                    )
                )
            ):
                # Preserve local in-session reporting that occurred during a refresh.
                for rid in rows.keys() & self._rows.keys():
                    if rows[rid]['type'] not in ('Movie', 'Episode'):
                        continue
                    for field in ('played', 'progress', 'ticks'):
                        rows[rid][field] = self._rows[rid].get(field, rows[rid][field])
                self._rows, self._paths, self._children, self._parents = rows, paths, children, parents
                self.snap = {
                    'library': [rows[k] for k in library],
                    'resume': [r for r in rows.values() if r.get('progress') and r['type'] in ('Movie', 'Episode')],
                    'at': time.time(),
                    'partial': self._scan_partial,
                }

    def children(self, rid, *, timeout=4, limit=None):
        with self.lock:
            return [self._rows[k] for k in self._children.get(rid, [])[:limit]]

    def episodes(self, query):
        with self.lock:
            return [
                r
                for r in self._rows.values()
                if r['type'] == 'Episode' and query.casefold() in (r['title'] + ' ' + r['seriesTitle']).casefold()
            ][:120]

    def row(self, rid):
        with self.lock:
            if rid not in self._rows:
                raise UserMessage('De gekozen bron is niet beschikbaar.')
            return dict(self._rows[rid])

    def detail(self, rid, *, timeout=4):
        row = self.row(rid)
        with self.lock:
            series, season = self._parents.get(rid, ('', ''))
        return dict(
            Id=rid,
            Name=row['title'],
            Type=row['type'],
            ParentIndexNumber=row['season'],
            IndexNumber=row['episode'],
            SeasonId=season,
            SeriesId=series,
        )

    def path_for(self, role, rid):
        with self.lock:
            return None if self.discarded else self._paths.get((role, rid))

    def report(self, rid, event, ticks):
        # Without a trusted duration do not invent a fractional progress score.
        # Keep a bookmark for this session; native Hades determines media length.
        with self.lock:
            if not self.discarded and rid in self._rows:
                self._rows[rid]['ticks'] = '0' if event == '/Stopped' else str(max(0, ticks))

    def available(self, rid):
        path = self.path_for('play', rid)
        if path is None:
            raise UserMessage('De gekozen bron is niet beschikbaar.')
        with logged(self.kind, 'play'), self.transport.open(path) as file:
            if not file.size:
                raise UserMessage('De originele videobron kon niet worden geopend.')
        return self.row(rid)


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 8

    def __init__(self, address, handler):
        self.slots = threading.BoundedSemaphore(6)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class FileRelay:
    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.cap = secrets.token_urlsafe(28)
        self.closed = threading.Event()
        relay = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def setup(self):
                super().setup()
                self.connection.settimeout(8)

            def do_HEAD(self):
                self.serve(True)

            def do_GET(self):
                self.serve(False)

            def serve(self, head):
                m = re.fullmatch(r'/([^/]+)/(poster|backdrop|play)/([0-9a-f]{32})(?:\?[^#]{0,80})?', self.path)
                if not m or not secrets.compare_digest(m[1], relay.cap) or relay.closed.is_set():
                    self.send_error(404)
                    return
                role, rid = m[2], m[3]
                path = catalogue.path_for(role, rid)
                if not path:
                    self.send_error(404)
                    return
                replied = False
                try:
                    with (
                        logged(catalogue.kind, 'stream' if role == 'play' else 'artwork'),
                        catalogue.transport.open(path) as file,
                    ):
                        size = file.size
                        if role != 'play' and not 0 < size <= MAX_ART:
                            self.send_error(404)
                            return
                        try:
                            lo, hi, ranged = range_bounds(self.headers.get('Range'), size)
                        except ValueError:
                            self.send_response(416)
                            self.send_header('Content-Range', f'bytes */{size}')
                            self.send_header('Content-Length', '0')
                            self.end_headers()
                            return
                        file.seek(lo)
                        self.send_response(206 if ranged else 200)
                        self.send_header(
                            'Content-Type', mimetypes.guess_type(path[-1])[0] or 'application/octet-stream'
                        )
                        self.send_header('Content-Length', str(max(0, hi - lo + 1)))
                        self.send_header('Accept-Ranges', 'bytes')
                        self.send_header('Cache-Control', 'private, no-store')
                        if ranged:
                            self.send_header('Content-Range', f'bytes {lo}-{hi}/{size}')
                        self.end_headers()
                        replied = True
                        if not head:
                            remaining = hi - lo + 1
                            while remaining > 0 and not relay.closed.is_set():
                                chunk = file.read(min(remaining, 256 * 1024))
                                if not chunk:
                                    raise OSError('Network media shortened')
                                try:
                                    self.wfile.write(chunk)
                                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                                    return
                                remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception:
                    if not replied:
                        with contextlib.suppress(OSError):
                            self.send_error(502)
                    self.close_connection = True

        self.http = BoundedHTTPServer(('127.0.0.1', 0), H)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def url(self, role, rid, version=''):
        if role not in ('play', 'poster', 'backdrop') or not self.catalogue.path_for(role, rid):
            return ''
        return f'http://127.0.0.1:{self.http.server_port}/{self.cap}/{role}/{rid}'

    def close(self):
        self.closed.set()
        self.http.shutdown()
        self.http.server_close()
