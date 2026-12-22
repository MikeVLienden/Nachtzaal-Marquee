"""NFS ABI, validation, read-only transport and lifecycle regressions."""

import ctypes as C
import errno
import os
import stat
import threading
import unittest

from app.nfs_transport import NfsTransport, _Dirent, _Native, _Stat, _MAX_READ, nfs_config


class FakeNfs:
    def __init__(self):
        self.open_calls = []
        self.mount_calls = []
        self.destroyed = []
        self.closed = []
        self.closed_dirs = []
        self.options = []
        self.next_context = 0
        self.fail_v4 = False
        self.version_by_context = {}
        self.read_error = None
        self.paths = {
            b'/': (stat.S_IFDIR, 9),
            b'/movies': (stat.S_IFDIR, 9),
            b'/movies/title.mkv': (stat.S_IFREG, 9),
            b'/movies/link': (stat.S_IFLNK, 9),
            b'/outside': (stat.S_IFDIR, 44),
            b'/outside/title.mkv': (stat.S_IFREG, 44),
        }
        self.payload = b'abcdefg'
        self.entries = [
            _Dirent(name=b'.', type=2),
            _Dirent(name=b'..', type=2),
            _Dirent(name=b'movies', type=2, mode=stat.S_IFDIR),
            _Dirent(name=b'title.mkv', type=1, mode=stat.S_IFREG),
            _Dirent(name=b'symlink', type=5, mode=stat.S_IFLNK),
            _Dirent(name=b'device', type=3),
            _Dirent(name=b'bad/name', type=1),
            _Dirent(name=b'bad\\name', type=1),
            _Dirent(name=b'invalid\xff', type=1),
            _Dirent(name=b'contradictory', type=1, mode=stat.S_IFDIR),
        ]

    def init(self):
        self.next_context += 1
        return self.next_context

    def destroy(self, context):
        self.destroyed.append(context)

    def option(self, context, value):
        self.options.append((context, value))

    debug = timeout = reconnect = tcp_syncnt = dircache = traverse = retrans = option

    def version(self, context, version):
        self.version_by_context[context] = version
        return 0

    def mount(self, context, host, export):
        self.mount_calls.append((context, host, export))
        return -errno.EPROTONOSUPPORT if self.fail_v4 and self.version_by_context[context] == 4 else 0

    def lstat(self, _, path, ptr):
        if path not in self.paths:
            return -errno.ENOENT
        mode, dev = self.paths[path]
        entry = C.cast(ptr, C.POINTER(_Stat)).contents
        entry.nfs_mode, entry.nfs_dev = mode, dev
        return 0

    def fstat(self, _, handle, ptr):
        entry = C.cast(ptr, C.POINTER(_Stat)).contents
        entry.nfs_mode, entry.nfs_dev = self.paths[b'/movies/title.mkv']
        entry.nfs_size = len(self.payload)
        return 0

    def opendir(self, _, path, ptr):
        C.cast(ptr, C.POINTER(C.c_void_p))[0] = 100
        self.index = 0
        return 0

    def readdir(self, *_):
        if self.index >= len(self.entries):
            return None
        result = self.entries[self.index]
        self.index += 1
        return C.pointer(result)

    def closedir(self, context, handle):
        self.closed_dirs.append((context, handle.value))

    def open(self, context, path, flags, ptr):
        self.open_calls.append((context, path, flags))
        C.cast(ptr, C.POINTER(C.c_void_p))[0] = 101
        return 0

    def pread(self, _context, _handle, offset, size, buffer):
        if self.read_error:
            return self.read_error
        data = self.payload[offset : offset + size]
        C.memmove(buffer, data, len(data))
        return len(data)

    def close(self, context, handle):
        self.closed.append((context, handle.value))
        return 0


class NfsSettingsTests(unittest.TestCase):
    def test_canonical_export_and_protocol(self):
        self.assertEqual(
            nfs_config('nfs://FILESERVER/mnt/user/My Movies/', '4'),
            {'url': 'nfs://fileserver/mnt/user/My%20Movies', 'protocol': '4'},
        )
        self.assertEqual(nfs_config('nfs://[2001:db8::1]/movies')['protocol'], 'auto')
        self.assertEqual(nfs_config('nfs://server/export/100%25')['url'], 'nfs://server/export/100%25')
        self.assertEqual(nfs_config('nfs://server/export/%C3%A9')['url'], 'nfs://server/export/%C3%A9')

    def test_invalid_export_no_sensitive_text_in_exception(self):
        invalid = (
            'smb://server/export',
            'nfs://',
            'nfs://server',
            'nfs://server/',
            'nfs://user:secret@server/export',
            'nfs://server:2049/export',
            'nfs://server:/export',
            'nfs://server/export?uid=0',
            'nfs://server/export#fragment',
            'nfs://server/../export',
            'nfs://server/%2e%2e/export',
            'nfs://server/export%2fother',
            'nfs://server/export%5cother',
            'nfs://server/export%00',
            'nfs://server/export//other',
            'nfs://server/export\nother',
            'nfs://server/%ZZ',
            'nfs://server..local/export',
            'nfs://[::1%25eth0]/export',
            'nfs://server/%FF',
            'nfs://server/export?',
        )
        for url in invalid:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, '^Invalid NFS export address$'):
                nfs_config(url)
        for value in ('2', '4.2', 'legacy', 'smb3'):
            with self.assertRaises(ValueError):
                nfs_config('nfs://server/export', value)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeNfs()
        self.transport = NfsTransport(nfs_config('nfs://server/exports/My%20Movies', '3'), _api=self.api)
        self.addCleanup(self.transport.close)

    def test_list_safe_entries_close_directory_and_context(self):
        self.assertEqual(self.transport.listdir(()), [('movies', True), ('title.mkv', False)])
        self.assertEqual(self.api.mount_calls, [(1, b'server', b'/exports/My Movies')])
        self.assertIn((1, 8000), self.api.options)
        self.assertEqual(self.api.closed_dirs, [(1, 100)])
        self.transport.close()
        self.transport.close()
        self.assertEqual(self.api.destroyed, [1])

    def test_read_only_file_seek_and_independent_scan(self):
        self.transport.listdir(())
        with self.transport.open(('movies', 'title.mkv')) as f:
            self.assertEqual(f.size, 7)
            self.assertEqual(f.read(2), b'ab')
            self.assertEqual(f.seek(4), 4)
            self.assertEqual(f.read(100), b'efg')
            self.assertEqual(f.read(1), b'')
            with self.assertRaises(ValueError):
                f.seek(-1)
            with self.assertRaises(ValueError):
                f.seek(8)
            f.close()
        self.assertEqual(self.api.open_calls, [(2, b'/movies/title.mkv', os.O_RDONLY | os.O_NOFOLLOW)])
        self.assertEqual(self.api.closed, [(2, 101)])
        self.assertEqual(self.api.destroyed, [2])
        self.transport.close()
        self.assertEqual(self.api.destroyed, [2, 1])

    def test_bounded_read(self):
        self.api.payload = b'A' * (_MAX_READ + 2)
        with self.transport.open(('movies', 'title.mkv')) as f:
            self.assertEqual(len(f.read(_MAX_READ + 3)), _MAX_READ)
            self.assertEqual(f.read(3), b'AA')

    def test_reject_unsafe_paths_before_mount(self):
        for parts in (('..',), ('movies/other',), ('bad\x00',), ('bad\\part',), ('',), ['movies']):
            with self.assertRaises(ValueError):
                self.transport.listdir(parts)
            with self.assertRaises(ValueError):
                with self.transport.open(parts):
                    self.fail('unexpected open')
        self.assertEqual(self.api.mount_calls, [])

    def test_skip_symlinks_cross_device_and_nonregular_objects(self):
        for parts in (('movies', 'link'), ('outside', 'title.mkv'), ('movies',)):
            with self.assertRaises(OSError):
                with self.transport.open(parts):
                    self.fail('unexpected open')
        self.assertEqual(self.api.open_calls, [])
        with self.assertRaises(OSError):
            self.transport.listdir(('outside',))

    def test_fstat_replaces_file_after_open(self):
        original = self.api.fstat

        def changed(context, handle, ptr):
            result = original(context, handle, ptr)
            C.cast(ptr, C.POINTER(_Stat)).contents.nfs_dev = 42
            return result

        self.api.fstat = changed
        with self.assertRaises(OSError):
            with self.transport.open(('movies', 'title.mkv')):
                self.fail('unexpected open')
        self.assertEqual(self.api.closed, [(1, 101)])
        self.assertEqual(self.api.destroyed, [1])

    def test_read_error_no_filename_context_leak_and_closes(self):
        self.api.read_error = -errno.ETIMEDOUT
        with self.assertRaisesRegex(OSError, 'NFS operation failed') as error:
            with self.transport.open(('movies', 'title.mkv')) as f:
                f.read(1)
        self.assertEqual(error.exception.errno, errno.ETIMEDOUT)
        self.assertNotIn('server', str(error.exception))
        self.assertNotIn('title.mkv', str(error.exception))
        self.assertEqual(self.api.closed, [(1, 101)])
        self.assertEqual(self.api.destroyed, [1])

    def test_auto_fallback_closes_failed_context(self):
        self.api.fail_v4 = True
        other = NfsTransport(nfs_config('nfs://server/export', 'auto'), _api=self.api)
        with other.open(('movies', 'title.mkv')) as f:
            self.assertEqual(f.read(4), b'abcd')
        other.close()
        self.assertEqual(self.api.version_by_context, {1: 4, 2: 3})
        self.assertEqual(self.api.destroyed, [1, 2])

    def test_active_file_cannot_read_after_transport_closes(self):
        with self.transport.open(('movies', 'title.mkv')) as f:
            self.transport.close()
            with self.assertRaises(OSError):
                f.read(1)
        with self.assertRaises(OSError):
            self.transport.listdir(())

    def test_invalid_paths_keep_healthy_scan_mount(self):
        for parts in (('missing',), ('outside',)):
            with self.assertRaises(OSError):
                self.transport.listdir(parts)
        self.transport.listdir(())
        self.assertEqual(len(self.api.mount_calls), 1)
        self.assertEqual(self.api.destroyed, [])

    def test_native_close_waits_for_inflight_read(self):
        entered, release, closed = (threading.Event() for _ in range(3))
        original = self.api.pread
        results = []

        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError('read was not released')
            return original(*args)

        def close_file(f):
            f.close()
            closed.set()

        self.api.pread = blocked
        with self.transport.open(('movies', 'title.mkv')) as f:
            reader = threading.Thread(target=lambda: results.append(f.read(4)))
            closer = threading.Thread(target=close_file, args=(f,))
            reader.start()
            try:
                self.assertTrue(entered.wait(2))
                closer.start()
                self.assertFalse(closed.wait(0.1))
                self.assertEqual(self.api.closed, [])
                self.assertEqual(self.api.destroyed, [])
            finally:
                release.set()
                reader.join(5)
                if closer.ident is not None:
                    closer.join(5)
            self.assertTrue(closed.is_set())
            self.assertEqual(results, [b'abcd'])
        self.assertEqual(self.api.closed, [(1, 101)])
        self.assertEqual(self.api.destroyed, [1])

    def test_close_cancels_pending_acquisition_without_blocking_others(self):
        entered, release, done = (threading.Event() for _ in range(3))
        original = self.api.mount
        errors = []

        def blocked(context, *args):
            if context == 1:
                entered.set()
                if not release.wait(5):
                    raise AssertionError('mount was not released')
            return original(context, *args)

        def acquire():
            try:
                with self.transport.open(('movies', 'title.mkv')):
                    errors.append('unexpected stream')
            except OSError as error:
                errors.append(error.errno)
            finally:
                done.set()

        self.api.mount = blocked
        opener = threading.Thread(target=acquire)
        opener.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.transport.listdir(()), [('movies', True), ('title.mkv', False)])
            self.transport.close()
            self.assertFalse(done.is_set())
            self.assertEqual(self.api.destroyed, [2])
        finally:
            release.set()
            opener.join(5)
        self.assertTrue(done.is_set())
        self.assertEqual(errors, [errno.EBADF])
        self.assertEqual(self.api.closed, [])
        self.assertEqual(self.api.destroyed, [2, 1])

    def test_close_during_scan_defers_destruction(self):
        entered, release = threading.Event(), threading.Event()
        original = self.api.readdir
        errors = []

        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError('scan was not released')
            return original(*args)

        def scan():
            try:
                self.transport.listdir(())
            except OSError as error:
                errors.append(error.errno)

        self.api.readdir = blocked
        worker = threading.Thread(target=scan)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.transport.close()
            self.assertEqual(self.api.destroyed, [])
        finally:
            release.set()
            worker.join(5)
        self.assertEqual(errors, [errno.EBADF])
        self.assertEqual(self.api.closed_dirs, [(1, 100)])
        self.assertEqual(self.api.destroyed, [1])

    def test_close_during_final_readdir_eof_discards_result(self):
        entered, release = threading.Event(), threading.Event()
        errors = []

        def blocked_eof(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError('EOF was not released')
            return None

        def scan():
            try:
                self.transport.listdir(())
                errors.append('unexpected result')
            except OSError as error:
                errors.append(error.errno)

        self.api.readdir = blocked_eof
        worker = threading.Thread(target=scan)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.transport.close()
            self.assertEqual(self.api.destroyed, [])
        finally:
            release.set()
            worker.join(5)
        self.assertEqual(errors, [errno.EBADF])
        self.assertEqual(self.api.closed_dirs, [(1, 100)])
        self.assertEqual(self.api.destroyed, [1])

    def test_close_during_fstat_rejects_stream_and_cleans_once(self):
        entered, release = threading.Event(), threading.Event()
        original = self.api.fstat
        errors = []

        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError('fstat was not released')
            return original(*args)

        def acquire():
            try:
                with self.transport.open(('movies', 'title.mkv')):
                    errors.append('unexpected stream')
            except OSError as error:
                errors.append(error.errno)

        self.api.fstat = blocked
        worker = threading.Thread(target=acquire)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.transport.close()
            self.assertEqual(self.api.destroyed, [])
        finally:
            release.set()
            worker.join(5)
        self.assertEqual(errors, [errno.EBADF])
        self.assertEqual(self.api.closed, [(1, 101)])
        self.assertEqual(self.api.destroyed, [1])

    def test_explicit_protocol_error_is_clear_and_sanitized(self):
        self.api.fail_v4 = True
        other = NfsTransport(nfs_config('nfs://server/export', '4'), _api=self.api)
        with self.assertRaisesRegex(OSError, 'NFSv4 connection failed'):
            other.listdir(())
        other.close()
        self.assertEqual(self.api.version_by_context, {1: 4})
        self.assertEqual(self.api.destroyed, [1])


class NativeAbiTests(unittest.TestCase):
    def test_old_and_new_pread_argument_order(self):
        calls = []

        class FakeDll:
            def __getattr__(self, _name):
                def fn(*args):
                    calls.append(args)
                    return 0

                return fn

        buf = C.create_string_buffer(8)
        modern = _Native(FakeDll(), True)
        old = _Native(FakeDll(), False)
        modern.pread(1, 2, 3, 4, buf)
        old.pread(1, 2, 3, 4, buf)
        self.assertEqual(calls, [(1, 2, buf, 4, 3), (1, 2, 3, 4, buf)])

    def test_native_structure_prefix_sizes(self):
        self.assertEqual(C.sizeof(_Stat), 136)
        if C.sizeof(C.c_void_p) == 8:
            self.assertEqual(_Dirent.name.offset, 8)
            self.assertEqual(_Dirent.type.offset, 24)
            self.assertEqual(_Dirent.mode.offset, 28)


if __name__ == '__main__':
    unittest.main()
