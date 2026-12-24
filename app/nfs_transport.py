"""Read-only, native NFS transport for the local-media catalogue.

Uses libnfs rather than kernel mounts or privileged shell commands. Bind only
the two verified ABI families; nfs_pread changed argument order in libnfs 6.
NFS AUTH_SYS is suitable for a trusted LAN and a server-enforced read-only
export, not an authenticated/encrypted internet media connection.
"""

from contextlib import contextmanager
import ctypes as C
import errno
import ipaddress
import os
import re
import stat
import threading
from urllib.parse import quote, unquote_to_bytes, urlsplit

_TIMEOUT_MS = 8000
_MAX_ENTRIES = 20000
_MAX_READ = 1024 * 1024
_MAX_PATH = 4096
_HOST = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\.?\Z')
_BAD_ESC = re.compile(r'%(?![0-9a-fA-F]{2})')


def _component(name):
    if (
        not isinstance(name, str)
        or not name
        or name in ('.', '..')
        or '/' in name
        or '\\' in name
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise ValueError('Invalid NFS path component')
    try:
        if len(name.encode('utf-8')) > 255:
            raise ValueError('Invalid NFS path component')
    except UnicodeError:
        raise ValueError('Invalid NFS path component') from None
    return name


def nfs_config(url, protocol='auto'):
    """Validate an explicit export URL, not credentials, ports or mount flags."""
    if not isinstance(url, str) or not isinstance(protocol, str):
        raise ValueError('Invalid NFS settings')
    url = url.strip()
    protocol = protocol.lower()
    if protocol not in ('auto', '3', '4'):
        raise ValueError('Unsupported NFS protocol')
    if len(url) > _MAX_PATH or any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise ValueError('Invalid NFS export address')
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (
            parsed.scheme != 'nfs'
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
            or parsed.query
            or parsed.fragment
            or '?' in url
            or '#' in url
            or '%' in host
        ):
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if not _HOST.fullmatch(host) or any(
                not label or len(label) > 63 or label.startswith('-') or label.endswith('-')
                for label in host.rstrip('.').split('.')
            ):
                raise ValueError from None
            authority = host
        else:
            authority = '[' + str(ip) + ']' if ip.version == 6 else str(ip)
        # Reject malformed authority such as an empty explicit port.
        if parsed.netloc.lower() != ('[' + host + ']' if ':' in host else host):
            raise ValueError
        export = parsed.path.rstrip('/')
        if not export.startswith('/') or not export or export == '/':
            raise ValueError
        segments = []
        for segment in export[1:].split('/'):
            if _BAD_ESC.search(segment):
                raise ValueError
            segments.append(_component(unquote_to_bytes(segment).decode('utf-8', 'strict')))
        path = '/' + '/'.join(quote(segment, safe='') for segment in segments)
        normalized = 'nfs://' + authority + path
        if len(normalized) > _MAX_PATH:
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError('Invalid NFS export address') from None
    return {'url': normalized, 'protocol': protocol}


def _remote_path(parts):
    if not isinstance(parts, tuple) or len(parts) > 128:
        raise ValueError('Invalid NFS path')
    path = ('/' + '/'.join(_component(item) for item in parts)).encode('utf-8')
    if len(path) > _MAX_PATH:
        raise ValueError('Invalid NFS path')
    return path


class _Stat(C.Structure):
    _fields_ = [
        ('nfs_' + field, C.c_uint64)
        for field in (
            'dev',
            'ino',
            'mode',
            'nlink',
            'uid',
            'gid',
            'rdev',
            'size',
            'blksize',
            'blocks',
            'atime',
            'mtime',
            'ctime',
            'atime_nsec',
            'mtime_nsec',
            'ctime_nsec',
            'used',
        )
    ]


class _Dirent(C.Structure):
    # Stable prefix of libnfs.h's nfsdirent on both known ABI families.
    _fields_ = [
        ('next', C.c_void_p),
        ('name', C.c_char_p),
        ('inode', C.c_uint64),
        ('type', C.c_uint32),
        ('mode', C.c_uint32),
    ]


def _check(status):
    if status < 0:
        code = -status
        if code not in errno.errorcode or code == errno.EPERM:
            code = errno.EIO
        # Do not expose libnfs's diagnostic string: it may contain a private
        # server address, export, or file name.
        raise OSError(code, 'NFS operation failed')
    return status


class _Native:
    def __init__(self, cdll, modern):
        self.lib = cdll
        self.modern = modern
        pointer = C.c_void_p
        char = C.c_char_p
        integer = C.c_int
        uint64 = C.c_uint64
        pptr = C.POINTER(pointer)

        def bind(name, result, *args, optional=False):
            fn = getattr(cdll, name, None)
            if fn is None and optional:
                return None
            if fn is None:
                raise OSError(errno.ENOSYS, 'Unsupported NFS library')
            fn.restype = result
            fn.argtypes = args
            return fn

        self.init = bind('nfs_init_context', pointer)
        self.destroy = bind('nfs_destroy_context', None, pointer)
        self.timeout = bind('nfs_set_timeout', None, pointer, integer)
        self.reconnect = bind('nfs_set_autoreconnect', None, pointer, integer)
        self.tcp_syncnt = bind('nfs_set_tcp_syncnt', None, pointer, integer)
        self.dircache = bind('nfs_set_dircache', None, pointer, integer)
        self.debug = bind('nfs_set_debug', None, pointer, integer)
        self.traverse = bind('nfs_set_auto_traverse_mounts', None, pointer, integer, optional=not modern)
        self.retrans = bind('nfs_set_retrans', None, pointer, integer, optional=True)
        self.version = bind('nfs_set_version', integer, pointer, integer)
        self.mount = bind('nfs_mount', integer, pointer, char, char)
        self.lstat = bind('nfs_lstat64', integer, pointer, char, C.POINTER(_Stat))
        self.fstat = bind('nfs_fstat64', integer, pointer, pointer, C.POINTER(_Stat))
        self.opendir = bind('nfs_opendir', integer, pointer, char, pptr)
        self.readdir = bind('nfs_readdir', C.POINTER(_Dirent), pointer, pointer)
        self.closedir = bind('nfs_closedir', None, pointer, pointer)
        self.open = bind('nfs_open', integer, pointer, char, integer, pptr)
        self.close = bind('nfs_close', integer, pointer, pointer)
        if modern:
            self._pread = bind('nfs_pread', integer, pointer, pointer, pointer, C.c_size_t, uint64)
        else:
            self._pread = bind('nfs_pread', integer, pointer, pointer, uint64, uint64, pointer)

    def pread(self, context, handle, offset, size, buffer):
        if self.modern:
            return self._pread(context, handle, buffer, size, offset)
        return self._pread(context, handle, offset, size, buffer)


def _load_native():
    # The donor privately bundles the verified .18.1.0 library. Ubuntu 24.04's
    # libnfs14 is useful for local development and has the old nfs_pread ABI.
    for path, modern in (
        ('/opt/nachtzaal/kodi-lib/libnfs.so.18', True),
        ('libnfs.so.18', True),
        ('libnfs.so.14', False),
    ):
        try:
            return _Native(C.CDLL(path), modern)
        except (OSError, AttributeError):
            continue
    raise OSError(errno.ENOSYS, 'NFS client unavailable')


class _Mount:
    def __init__(self, api, host, export, protocol):
        self.api = api
        self.context = None
        self.device = None
        try:
            for version in (4, 3) if protocol == 'auto' else (int(protocol),):
                context = api.init()
                if not context:
                    raise OSError(errno.ENOMEM, 'NFS client unavailable')
                self.context = context
                try:
                    api.debug(context, 0)
                    api.timeout(context, _TIMEOUT_MS)
                    api.reconnect(context, 0)
                    api.tcp_syncnt(context, 2)
                    api.dircache(context, 0)
                    if api.traverse is not None:
                        api.traverse(context, 0)
                    if api.retrans is not None:
                        api.retrans(context, 0)
                    _check(api.version(context, version))
                    _check(api.mount(context, host, export))
                    root = self.stat(b'/')
                    if not stat.S_ISDIR(root.nfs_mode):
                        raise OSError(errno.ENOTDIR, 'Invalid NFS export')
                    self.device = root.nfs_dev
                    return
                except OSError as error:
                    self.close()
                    if protocol != 'auto' or version == 3:
                        message = (
                            'NFSv4/v3 connection failed' if protocol == 'auto' else f'NFSv{version} connection failed'
                        )
                        raise OSError(error.errno, message) from None
        except BaseException:
            self.close()
            raise

    def stat(self, path):
        data = _Stat()
        _check(self.api.lstat(self.context, path, C.byref(data)))
        return data

    def verify_path(self, parts, directory):
        path = _remote_path(parts)
        # Never construct a path from unvalidated components or intentionally
        # follow symlinks. Check each prefix with lstat; the server's export
        # boundary remains the authority for confinement (directory races).
        for index in range(1, len(parts) + 1):
            entry = self.stat(_remote_path(parts[:index]))
            is_dir = index != len(parts) or directory
            if entry.nfs_dev != self.device or (
                not stat.S_ISDIR(entry.nfs_mode) if is_dir else not stat.S_ISREG(entry.nfs_mode)
            ):
                raise OSError(errno.EACCES, 'Invalid NFS object')
        return path

    def close(self):
        if self.context is not None:
            context, self.context = self.context, None
            self.api.destroy(context)


class _File:
    def __init__(self, mount, handle, size, owner):
        self._mount = mount
        self._handle = handle
        self._owner = owner
        self._offset = 0
        self._lock = threading.Lock()
        self.size = size

    def _ensure_open(self):
        if self._handle is None or self._owner._closed:
            raise OSError(errno.EBADF, 'NFS file closed')

    def seek(self, offset):
        if type(offset) is not int or not 0 <= offset <= self.size:
            raise ValueError('Invalid NFS file offset')
        with self._lock:
            self._ensure_open()
            self._offset = offset
            return offset

    def read(self, size):
        if type(size) is not int or size < 0:
            raise ValueError('Invalid NFS read size')
        # ctypes releases the GIL around native operations. A file handle and
        # its mount are exclusive to this lock until native cleanup is done.
        with self._lock:
            self._ensure_open()
            count = min(size, self.size - self._offset, _MAX_READ)
            if not count:
                return b''
            buffer = C.create_string_buffer(count)
            received = _check(self._mount.api.pread(self._mount.context, self._handle, self._offset, count, buffer))
            if received > count:
                raise OSError(errno.EIO, 'Invalid NFS read response')
            self._offset += received
            return buffer.raw[:received]

    def close(self):
        with self._lock:
            if self._handle is not None:
                handle, self._handle = self._handle, None
                try:
                    self._mount.api.close(self._mount.context, handle)
                finally:
                    self._mount.close()


class NfsTransport:
    """FileTransport interface; one independent session per streaming request."""

    def __init__(self, config, *, _api=None):
        data = nfs_config(config.get('url'), config.get('protocol', 'auto'))
        parsed = urlsplit(data['url'])
        self._host = parsed.hostname.encode('ascii')
        self._export = unquote_to_bytes(parsed.path)
        self._protocol = data['protocol']
        self._api = _api if _api is not None else _load_native()
        self._mount = None
        self._closed = False
        self._scan_active = False
        self._state_lock = threading.Lock()
        self._scan_lock = threading.Lock()

    def _ensure_open(self):
        if self._closed:
            raise OSError(errno.EBADF, 'NFS connection closed')

    def _connect(self):
        self._ensure_open()
        mount = _Mount(self._api, self._host, self._export, self._protocol)
        if self._closed:
            mount.close()
            self._ensure_open()
        return mount

    def _list(self, mount, parts):
        path = mount.verify_path(parts, directory=True)
        self._ensure_open()
        handle = C.c_void_p()
        _check(self._api.opendir(mount.context, path, C.byref(handle)))
        if not handle:
            raise OSError(errno.EIO, 'Invalid NFS directory response')
        try:
            result = []
            for index in range(_MAX_ENTRIES + 1):
                self._ensure_open()
                pointer = self._api.readdir(mount.context, handle)
                if not pointer:
                    return result
                if index == _MAX_ENTRIES:
                    raise OSError(errno.EOVERFLOW, 'NFS directory too large')
                entry = pointer.contents
                if entry.type not in (1, 2):  # NF3REG / NF3DIR (also NFSv4)
                    continue
                try:
                    name = _component(entry.name.decode('utf-8', 'strict'))
                except (AttributeError, ValueError, UnicodeError):
                    continue
                kind = stat.S_IFMT(entry.mode)
                if kind not in (0, stat.S_IFDIR if entry.type == 2 else stat.S_IFREG):
                    continue
                result.append((name, entry.type == 2))
        finally:
            self._api.closedir(mount.context, handle)

    def listdir(self, parts):
        _remote_path(parts)
        with self._scan_lock:
            with self._state_lock:
                self._ensure_open()
                self._scan_active = True
            success = False
            try:
                if self._mount is None:
                    self._mount = self._connect()
                result = self._list(self._mount, parts)
                success = True
            except BaseException as error:
                # Harmless path errors do not poison a healthy scan context.
                if not isinstance(error, OSError) or error.errno not in (
                    errno.ENOENT,
                    errno.ENOTDIR,
                    errno.EACCES,
                    errno.ELOOP,
                    errno.EOVERFLOW,
                ):
                    mount, self._mount = self._mount, None
                    if mount is not None:
                        mount.close()
                raise
            finally:
                # A non-blocking close during a scan leaves context destruction
                # to this exclusive owner, after native operations finish.
                with self._state_lock:
                    self._scan_active = False
                    cancelled = self._closed
                    mount = None
                    if cancelled:
                        mount, self._mount = self._mount, None
                if mount is not None:
                    mount.close()
                if success and cancelled:
                    # Linearize a successful result against close() under
                    # the same state lock, including the final readdir EOF.
                    raise OSError(errno.EBADF, 'NFS connection closed')
            return result

    @contextmanager
    def open(self, parts):
        _remote_path(parts)
        if not parts:
            raise ValueError('Invalid NFS file path')
        mount = self._connect()  # Independent sessions mount outside any state lock.
        handle = C.c_void_p()
        try:
            path = mount.verify_path(parts, directory=False)
            self._ensure_open()
            _check(self._api.open(mount.context, path, os.O_RDONLY | os.O_NOFOLLOW, C.byref(handle)))
            if not handle:
                raise OSError(errno.EIO, 'Invalid NFS file response')
            info = _Stat()
            _check(self._api.fstat(mount.context, handle, C.byref(info)))
            if info.nfs_dev != mount.device or not stat.S_ISREG(info.nfs_mode) or info.nfs_size > 2**63 - 1:
                raise OSError(errno.EACCES, 'Invalid NFS file')
            with self._state_lock:
                self._ensure_open()
                stream = _File(mount, handle, info.nfs_size, self)
                # All cleanup now belongs to the synchronized file owner.
                mount, handle = None, C.c_void_p()
            try:
                yield stream
            finally:
                stream.close()
        finally:
            if mount is not None:
                try:
                    if handle:
                        self._api.close(mount.context, handle)
                finally:
                    mount.close()

    def close(self):
        with self._state_lock:
            self._closed = True
            mount = None
            if not self._scan_active:
                mount, self._mount = self._mount, None
        if mount is not None:
            mount.close()
