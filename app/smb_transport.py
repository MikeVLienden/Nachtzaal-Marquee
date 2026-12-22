"""Read-only SMB2/3 using the OS's Samba client ABI.

Credentials are passed only into the native authentication callback, never in
a URI, process argument, HTTP relay, or exception text.
"""

import ctypes as C
import errno
import os
import re
import threading
import urllib.parse as ur
from contextlib import contextmanager

from .i18n import UserMessage

P = C.c_void_p
I = C.c_int
S = C.c_char_p
OFF = C.c_int64
AUTH = C.CFUNCTYPE(None, P, S, S, P, I, P, I, P, I)
# Samba's libsmbclient internals have shared mutable state even with
# different SMBCCTX handles (Samba maintainer discussions: 2016, 2021).
# Keep native calls serialized rather than risking a native data race.
# Reuse scan contexts and pause catalogue scans during playback.
_LOCK = threading.RLock()
BAD = 'Ongeldig SMB-adres. Gebruik smb://server/share.'
READ_LIMIT = 1024 * 1024


def component(name):
    if (
        not isinstance(name, str)
        or not name
        or len(name.encode('utf-8')) > 1024
        or name in ('.', '..')
        or any(ch in name for ch in '\\\x00/:')
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
    ):
        raise UserMessage(BAD)
    return name


def smb_config(url, user='', password='', protocol='auto'):
    if not isinstance(url, str) or not isinstance(user, str) or not isinstance(password, str):
        raise UserMessage(BAD)
    url = url.strip()
    if url.startswith('//'):
        url = 'smb:' + url
    try:
        split = ur.urlsplit(url)
        host = split.hostname
        if not host or split.scheme != 'smb' or split.username is not None or split.password is not None:
            raise ValueError
        if split.port is not None or split.fragment or split.query or not re.fullmatch(r'[A-Za-z0-9._-]{1,253}', host):
            raise ValueError
        parts = tuple(component(ur.unquote(part, errors='strict')) for part in split.path.strip('/').split('/'))
        if not parts:
            raise ValueError
    except (ValueError, UnicodeError):
        raise UserMessage(BAD) from None
    if protocol not in ('auto', 'smb2', 'smb3'):
        raise UserMessage('Kies SMB2, SMB3 of Automatisch.')
    if (
        len(user.encode()) > 128
        or len(password.encode()) > 256
        or any(ch in user + password for ch in '\x00\r\n')
        or ('\\' in user and (user.count('\\') != 1 or any(not s for s in user.split('\\'))))
        or (not user and password)
    ):
        raise UserMessage('Ongeldige SMB-inloggegevens.')
    return {
        'url': 'smb://' + host + '/' + '/'.join(ur.quote(x, safe='') for x in parts),
        'user': user,
        'password': password,
        'protocol': protocol,
    }


class _Dirent(C.Structure):
    _fields_ = [
        ('kind', C.c_uint),
        ('length', C.c_uint),
        ('commentlen', C.c_uint),
        ('comment', P),
        ('namelen', C.c_uint),
        ('name', C.c_char * 1),
    ]


def _check(value, *, pointer=False):
    if not value if pointer else value < 0:
        e = C.get_errno() or errno.EIO
        # os.strerror(errno) only: do not include paths, hostnames or credentials.
        raise OSError(e, os.strerror(e))
    return value


def _bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype = result
    f.argtypes = args
    return f


class _Context:
    def __init__(self, config):
        self.lib = C.CDLL('libsmbclient.so.0', use_errno=True)
        self.url = ur.urlsplit(config['url'])
        self.share = ur.unquote(self.url.path.strip('/').split('/')[0])
        username = config['user']
        self.domain, _, self.username = username.rpartition('\\')
        self.password = config['password']
        self.auth = AUTH(self._authenticate)
        self.ctx = None
        try:
            with _LOCK:
                self.ctx = _check(_bind(self.lib, 'smbc_new_context', P)(), pointer=True)
                _bind(self.lib, 'smbc_setFunctionAuthDataWithContext', None, P, AUTH)(self.ctx, self.auth)
                _bind(self.lib, 'smbc_setDebug', None, P, I)(self.ctx, 0)
                _bind(self.lib, 'smbc_setTimeout', None, P, I)(self.ctx, 5000)
                for opt in ('UseKerberos', 'FallbackAfterKerberos', 'UseCCache', 'UrlEncodeReaddirEntries'):
                    _bind(self.lib, 'smbc_setOption' + opt, None, P, I)(self.ctx, 0)
                _bind(self.lib, 'smbc_setOptionNoAutoAnonymousLogin', None, P, I)(self.ctx, bool(username))
                # Explicit dialect bounds cover both complete protocol
                # families, rather than forcing each family's newest dialect.
                lower, upper = {
                    'auto': (b'SMB2_02', b'SMB3_11'),
                    'smb2': (b'SMB2_02', b'SMB2_10'),
                    'smb3': (b'SMB3_00', b'SMB3_11'),
                }[config['protocol']]
                if not _bind(self.lib, 'smbc_setOptionProtocols', I, P, S, S)(self.ctx, lower, upper):
                    raise OSError(errno.ENOTSUP, 'SMB protocol unavailable')
                _check(_bind(self.lib, 'smbc_init_context', P, P)(self.ctx), pointer=True)
                self.opendir = self._function('Opendir', P, S)
                self.readdir = self._function('Readdir', C.POINTER(_Dirent), P)
                self.closedir = self._function('Closedir', I, P)
                self.open = self._function('Open', P, S, I, C.c_uint)
                self.read = self._function('Read', C.c_ssize_t, P, P, C.c_size_t)
                self.lseek = self._function('Lseek', OFF, P, OFF, I)
                self.close_file = self._function('Close', I, P)
        except BaseException:
            self.close()
            raise

    def _function(self, name, result, *args):
        address = _bind(self.lib, 'smbc_getFunction' + name, P, P)(self.ctx)
        if not address:
            raise OSError(errno.ENOTSUP, 'SMB operation unavailable')
        return C.CFUNCTYPE(result, P, *args, use_errno=True)(address)

    def _authenticate(self, ctx, server, share, domain, dlen, user, ulen, password, plen):
        # Never pass credentials to another host or a DFS target. The share
        # name may be empty during server authentication; bind host and share
        # when available.
        allowed = (
            bool(server)
            and server.lower() == self.url.hostname.encode().lower()
            and (not share or share.lower() == self.share.encode().lower())
        )
        for address, capacity, value in (
            (domain, dlen, self.domain),
            (user, ulen, self.username or 'guest'),
            (password, plen, self.password),
        ):
            if capacity > 0 and address:
                raw = value.encode() if allowed else b''
                if len(raw) >= capacity:
                    raw = b''
                C.memset(address, 0, capacity)
                C.memmove(address, raw, len(raw))

    def close(self):
        with _LOCK:
            if self.ctx:
                _bind(self.lib, 'smbc_free_context', I, P, I)(self.ctx, 1)
                self.ctx = None


class _File:
    def __init__(self, ctx, handle):
        self.ctx, self.handle = ctx, handle
        with _LOCK:
            self.size = _check(ctx.lseek(ctx.ctx, handle, 0, os.SEEK_END))
            self.seek(0)

    def seek(self, offset):
        if not 0 <= offset <= self.size:
            raise ValueError('Invalid offset')
        with _LOCK:
            if _check(self.ctx.lseek(self.ctx.ctx, self.handle, offset, os.SEEK_SET)) != offset:
                raise OSError(errno.EIO, 'SMB seek failed')

    def read(self, size):
        if not 0 <= size <= READ_LIMIT:
            raise ValueError('Invalid read length')
        buffer = C.create_string_buffer(size)
        with _LOCK:
            count = _check(self.ctx.read(self.ctx.ctx, self.handle, buffer, size))
        return buffer.raw[:count]


class SmbTransport:
    def __init__(self, config):
        self._local = threading.local()
        self.config = smb_config(
            config['url'], config.get('user', ''), config.get('password', ''), config.get('protocol', 'auto')
        )

    def _url(self, parts):
        return (self.config['url'] + ''.join('/' + ur.quote(component(p), safe='') for p in parts)).encode()

    @contextmanager
    def scan(self):
        if getattr(self._local, 'ctx', None):
            yield
            return
        ctx = _Context(self.config)
        self._local.ctx = ctx
        try:
            yield
        finally:
            self._local.ctx = None
            ctx.close()

    def listdir(self, parts):
        scan = getattr(self._local, 'ctx', None)
        ctx = scan or _Context(self.config)
        try:
            with _LOCK:
                handle = _check(ctx.opendir(ctx.ctx, self._url(parts)), pointer=True)
            result = []
            try:
                while True:
                    with _LOCK:
                        C.set_errno(0)
                        ptr = ctx.readdir(ctx.ctx, handle)
                        if not ptr:
                            if C.get_errno():
                                _check(-1)
                            break
                        entry = ptr.contents
                        if entry.kind not in (7, 8) or entry.namelen > 1024:
                            continue
                        is_dir = entry.kind == 7
                        name = C.string_at(C.addressof(entry) + _Dirent.name.offset, entry.namelen).decode(
                            'utf-8', errors='strict'
                        )
                    try:
                        result.append((component(name), is_dir))
                    except UserMessage:
                        continue
                    if len(result) > 20000:
                        raise UserMessage('De netwerkmap bevat te veel bestanden.')
            finally:
                with _LOCK:
                    ctx.closedir(ctx.ctx, handle)
            return result
        finally:
            if scan is None:
                ctx.close()

    @contextmanager
    def open(self, parts):
        ctx = _Context(self.config)
        try:
            with _LOCK:
                handle = _check(ctx.open(ctx.ctx, self._url(parts), os.O_RDONLY, 0), pointer=True)
            try:
                yield _File(ctx, handle)
            finally:
                with _LOCK:
                    ctx.close_file(ctx.ctx, handle)
        finally:
            ctx.close()

    def close(self):
        # Contexts are request-scoped and always closed by their owners.
        pass
