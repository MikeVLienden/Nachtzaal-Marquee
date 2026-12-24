import ctypes as C
import errno
import threading
from queue import Queue
from unittest.mock import patch

import unittest
from PySide6.QtCore import QObject, Qt

from app import smb_transport as smb
from app.main import Backend


def entry(kind, name):
    buf = C.create_string_buffer(128)
    ptr = C.cast(buf, C.POINTER(smb._Dirent))
    ptr.contents.kind = kind
    ptr.contents.namelen = len(name)
    C.memmove(C.addressof(buf) + smb._Dirent.name.offset, name, len(name))
    return ptr


class ShareTests(unittest.TestCase):
    def test_auth_scope(self):
        ctx = smb._Context.__new__(smb._Context)
        ctx.url = smb.ur.urlsplit('smb://box/')
        ctx.share = ''
        ctx.domain, ctx.username, ctx.password = 'domain', 'fixture', 'dummy'
        buffers = [C.create_string_buffer(32) for _ in range(3)]

        def auth(host, share):
            ctx._authenticate(None, host, share, *(x for buf in buffers for x in (buf, 32)))
            return tuple(buf.value for buf in buffers)

        assert auth(b'BOX', b'IPC$') == (b'domain', b'fixture', b'dummy')
        assert auth(b'other', b'IPC$') == (b'', b'', b'')
        assert auth(b'box', b'Films') == (b'', b'', b'')
        ctx.domain = ctx.username = ctx.password = ''
        assert auth(b'box', b'') == (b'', b'guest', b'')

    def test_native_root(self):
        with patch.object(smb, '_Context') as factory:
            ctx = factory.return_value
            ctx.readdir.side_effect = [
                entry(3, b'Film #1'),
                entry(3, b'C$'),
                entry(4, b'Print'),
                entry(6, b'IPC'),
                entry(7, b'Dir'),
                entry(3, b'a/b'),
                entry(3, b'\xff'),
                None,
            ]
            rows = smb.list_shares('smb://BOX/old/path', '', '', 'auto', threading.Event())
            assert rows == [{'name': 'Film #1', 'address': 'box/Film%20%231'}]
            ctx.opendir.assert_called_once_with(ctx.ctx, b'smb://box/')
            ctx.closedir.assert_called_once()
            ctx.close.assert_called_once()
            ctx.open.assert_not_called()

    def test_read_failure(self):
        def denied(*args):
            C.set_errno(errno.EACCES)

        with patch.object(smb, '_Context') as factory:
            ctx = factory.return_value
            ctx.readdir.side_effect = denied
            with self.assertRaises(PermissionError):
                smb.list_shares('box', '', '', 'smb2', threading.Event())
            ctx.closedir.assert_called_once()
            ctx.close.assert_called_once()

    def test_invalid(self):
        for bad in [
            'x@y',
            'box:445',
            'box?',
            'x#y',
            'box\\dir',
            'box\n',
            'a..b',
            '999.0.0.1',
            'box/%2f',
            'box/..',
            'http://box',
            '[::1]x',
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                smb.share_config(bad, '', '', 'auto')

    def test_legacy_config_host_grammar_preserved(self):
        for host in ('nas-', '-nas', 'a..b', '123', 'nas._lan'):
            assert smb.smb_config('smb://' + host + '/Films')['url'] == 'smb://' + host + '/Films'
        for host in ('nas-', '-nas', 'a..b', '123'):
            with self.assertRaises(ValueError):
                smb.share_config(host, '', '', 'auto')
        for host in ('user@box', 'box:445', 'box?other', 'box%40other'):
            with self.assertRaises(ValueError):
                smb.smb_config('smb://' + host + '/Films')

    def test_ip(self):
        for value in ('::1', '//[::1]/old', 'smb://[::1]'):
            assert smb.share_config(value, '', '', 'smb3')['url'] == 'smb://[::1]/'
        assert smb.smb_config('smb://[::1]/Films')['url'] == 'smb://[::1]/Films'
        with self.assertRaises(ValueError):
            smb.share_config('192.0.2.1', '', '', 'smb1')

    def test_backend(self):
        b = Backend.__new__(Backend)
        QObject.__init__(b)
        b.pair_id = 0
        b.epoch = 0
        b.prefs = {}
        callbacks = Queue()
        b.done.connect(callbacks.put, Qt.DirectConnection)
        emitted = []
        b.smbSharesReady.connect(lambda *args: emitted.append(args))
        started, release = threading.Event(), threading.Event()

        def blocked(*args):
            started.set()
            release.wait(3)
            return [{'name': 'stale'}]

        with patch('app.main.list_shares') as listing:
            listing.side_effect = blocked
            b.smbShares(1, 'box', '', '', 'auto')
            assert started.wait(2)
            b.cancelSmbShares()
            for ticket in (2, 3, 1):
                b.smbShares(ticket, 'box', '', '', 'auto')
            assert listing.call_count == 1
            release.set()
            listing.side_effect = PermissionError('private')
            callbacks.get(timeout=3)()
            callbacks.get(timeout=3)()
            assert listing.call_count == 2
            assert emitted == [(1, [], 'This user does not have access.')]
            b.prefs['interfaceLanguage'] = 'nl'
            listing.side_effect = RuntimeError('private')
            b.smbShares(4, 'box', '', '', 'auto')
            callbacks.get(timeout=3)()
            assert emitted[-1][2] and 'private' not in emitted[-1][2]
            listing.side_effect = None
            listing.return_value = [{'name': 'Films', 'address': 'box/Films'}]
            b.smbShares(5, 'box', '', '', 'auto')
            callback = callbacks.get(timeout=3)
            b.cancelPair()
            callback()
            assert len(emitted) == 2
            b.smbShares(6, 'box', '', '', 'auto')
            callbacks.get(timeout=3)()
            assert emitted[-1] == (6, listing.return_value, '')

    def test_deadline_closes_context_and_handle_on_late_eof(self):
        now = [0]

        def late_eof(*_args):
            now[0] = 16
            return None

        with patch.object(smb, '_Context') as factory, patch.object(smb.time, 'monotonic', side_effect=lambda: now[0]):
            ctx = factory.return_value
            ctx.readdir.side_effect = late_eof
            with self.assertRaises(TimeoutError):
                smb.list_shares('box', '', '', 'auto', threading.Event())
            ctx.closedir.assert_called_once()
            ctx.close.assert_called_once()
            ctx.readdir.assert_called_once()
            ctx.set_timeout.assert_called_with(5000)

    def test_playback_can_acquire_native_lock_between_share_entries(self):
        first_entry = threading.Event()
        playback_acquired = threading.Event()
        native_active = threading.Event()
        original_component = smb.component

        def playback():
            assert first_entry.wait(2)
            with smb._LOCK:
                assert not native_active.is_set()
                playback_acquired.set()

        def during_validation(name):
            # Config parsing occurs before opening the enumeration.
            if name == 'Film':
                assert not smb._LOCK._is_owned()
                first_entry.set()
                assert playback_acquired.wait(2)
            return original_component(name)

        with patch.object(smb, '_Context') as factory, patch.object(smb, 'component', side_effect=during_validation):
            ctx = factory.return_value
            native_rows = iter([entry(3, b'Film'), entry(3, b'TV'), None])

            def read(*_args):
                assert smb._LOCK._is_owned()
                native_active.set()
                try:
                    return next(native_rows)
                finally:
                    native_active.clear()

            ctx.readdir.side_effect = read
            worker = threading.Thread(target=playback, daemon=True)
            worker.start()
            rows = smb.list_shares('box', '', '', 'auto', threading.Event())
            worker.join(2)
            assert not worker.is_alive() and playback_acquired.is_set()
            assert [r['name'] for r in rows] == ['Film', 'TV']

    def test_discovery_and_share_lane(self):
        b = Backend.__new__(Backend)
        QObject.__init__(b)
        b.pair_id = b.epoch = 0
        b.prefs = {}
        callbacks = Queue()
        b.done.connect(callbacks.put, Qt.DirectConnection)
        servers = []
        shares = []
        b.smbServersReady.connect(lambda *args: servers.append(args))
        b.smbSharesReady.connect(lambda *args: shares.append(args))
        started, release = threading.Event(), threading.Event()

        def discover(cancelled):
            started.set()
            release.wait(3)
            assert cancelled()
            return [{'name': 'stale', 'address': 'stale'}]

        with (
            patch('app.main.discover_smb_servers', side_effect=discover) as discovery,
            patch('app.main.list_shares') as listing,
        ):
            listing.return_value = [{'name': 'Films', 'address': 'box/Films'}]
            b.discoverSmbServers(1)
            assert started.wait(2)
            b.smbShares(2, 'box', 'fixture', 'dummy', 'smb3')
            assert listing.call_count == 0
            release.set()
            callbacks.get(timeout=3)()
            callbacks.get(timeout=3)()
            assert not servers
            assert shares == [(2, listing.return_value, '')]
            discovery.side_effect = None
            discovery.return_value = [{'name': '192.0.2.1', 'address': '192.0.2.1'}]
            b.discoverSmbServers(3)
            callbacks.get(timeout=3)()
            assert servers == [(3, discovery.return_value, '')]
            b.discoverSmbServers(4)
            callback = callbacks.get(timeout=3)
            b.epoch += 1
            callback()
            assert len(servers) == 2 and servers[-1][:2] == (4, []) and servers[-1][2]
            # An unrelated epoch change while newest request is queued behind
            # a cancelled native worker must also finish the live UI ticket.
            started.clear()
            release.clear()
            discovery.side_effect = discover
            b.discoverSmbServers(5)
            assert started.wait(2)
            b.smbShares(6, 'box', 'fixture', 'dummy', 'smb3')
            b.epoch += 1
            release.set()
            callbacks.get(timeout=3)()
            assert shares[-1][:2] == (6, []) and shares[-1][2]
            assert listing.call_count == 1
            assert len(servers) == 2
            with patch('app.main.threading.Thread.start', side_effect=RuntimeError('private')):
                b.discoverSmbServers(7)
            assert b._share_active is None and servers[-1][0] == 7
            assert servers[-1][2] and 'private' not in servers[-1][2]


if __name__ == '__main__':
    unittest.main()
