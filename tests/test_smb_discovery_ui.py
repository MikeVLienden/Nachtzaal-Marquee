"""One SMB discovery menu: explicit server/share selection, no network or saved accounts."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QPointF, QUrl, Qt, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        os.environ.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
        from app.main import Backend

        class Fixture(Backend):
            def __init__(self):
                super().__init__(allow_display=False)
                self.discoveries = []
                self.scans = []
                self.cancellations = 0
                self.logins = []

            @Slot(int)
            def discoverSmbServers(self, ticket):
                self.discoveries.append(ticket)

            @Slot(int, str, str, str, str)
            def smbShares(self, ticket, address, user, password, protocol):
                self.scans.append((ticket, address, user, password, protocol))

            @Slot()
            def cancelSmbShares(self):
                self.cancellations += 1

            @Slot(str, result='QVariantMap')
            def networkSettings(self, provider):
                return {'protocol': 'smb3' if provider == 'smb' else '3'}

            @Slot(str, str, str, str, str)
            def networkLogin(self, provider, address, user, password, protocol):
                self.logins.append((provider, address, user, password, protocol))

        app = QGuiApplication([])
        b = Fixture()
        assert b.smbServerIdentity('SMB://SERVER/Movies') == 'server'
        assert b.smbServerIdentity('2001:0db8:0:0:0:0:0:4') == '[2001:db8::4]'
        assert b.smbShareIdentity('[2001:db8::4]/TV%20Shows') == '[2001:db8::4]'
        for malformed in (
            'host',
            'host/..',
            'host/Movies/other',
            'host/%2F',
            'host/%GG',
            'host/TV Shows',
            'evil@host/Movies',
            'smb://host/Movies',
            'host/Movies?x',
        ):
            assert not b.smbShareIdentity(malformed)
        e = QQmlApplicationEngine()
        for name, value in dict(hub=b, filmOSPlayer=None, windowed=True).items():
            e.rootContext().setContextProperty(name, value)
        errors = []
        e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        e.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert e.rootObjects(), errors
        w = e.rootObjects()[0]
        w.resize(3840, 2160)

        def tick():
            QTest.qWait(70)

        def key(code):
            QTest.keyClick(w, code)
            tick()

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def named(name):
            return w.findChild(QQuickItem, name)

        def click(item):
            p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            assert 0 < p.x() < w.width() and 0 < p.y() < w.height()
            QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, p.toPoint())
            tick()

        def options():
            value = sheet.property('options')
            return value.toVariant() if hasattr(value, 'toVariant') else value

        def open_smb():
            w.activateTab(3)
            w.enterContent()
            key(Qt.Key_Right)
            sections = w.property('settingSections').toVariant()
            index = next(i for i, row in enumerate(sections[0]['rows']) if row[0] == 30)
            for _ in range(index):
                key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert w.property('mode') == 'networklogin' and w.property('networkKind') == 'smb'
            assert address.hasActiveFocus() and find.isVisible()

        def begin_mouse():
            click(find)
            assert sheet.isVisible() and sheet.property('options') is not None
            assert options() == [] and w.property('smbSharePending')
            return b.discoveries[-1]

        def server_result(ticket):
            b.smbServersReady.emit(
                ticket,
                [
                    None,
                    'not a row',
                    {'name': 'Not a canonical server', 'address': '192.0.2.99/Movies'},
                    {'name': '192.0.2.10', 'address': '192.0.2.10'},
                    {'name': '192.0.2.20', 'address': '192.0.2.20'},
                ],
                '',
            )
            tick()

        def share_result(ticket, host):
            b.smbSharesReady.emit(
                ticket,
                [
                    None,
                    123,
                    {'name': 'Foreign server', 'address': '192.0.2.99/Movies'},
                    {'name': 'Traversal', 'address': host + '/%2E%2E'},
                    {'name': 'Bad encoding', 'address': host + '/%GG'},
                    {'name': 'Movies', 'address': host + '/Movies'},
                    {'name': 'TV Shows', 'address': host + '/TV%20Shows'},
                ],
                '',
            )
            tick()

        address = named('networkAddress')
        username = named('networkUser')
        secret = named('networkPassword')
        find = next(x for x in walk(w.contentItem()) if x.objectName() == 'networkFindShares')
        protocol = named('networkProtocolButton')
        connect = named('networkLogin')
        sheet = named('smbSharesSheet')
        assert all(item is not None for item in (address, username, secret, find, protocol, connect, sheet))
        try:
            for lang in ('nl', 'en'):
                b.setInterfaceLanguage(lang)
                e.setUiLanguage(lang)
                open_smb()
                assert find.property('text') == ('Find SMB Shares' if lang == 'en' else 'Zoek SMB Shares')
                assert not address.property('text')
                # Remote-only path from the focused address via the protocol
                # button to the single discovery button, even with no address.
                for _ in range(3):
                    key(Qt.Key_Down)
                assert protocol.hasActiveFocus()
                key(Qt.Key_Right)
                assert find.hasActiveFocus()
                key(Qt.Key_Return)
                first = b.discoveries[-1]
                assert sheet.isVisible() and sheet.property('heading') == find.property('text')
                assert options() == [] and w.property('smbSharePending')
                # A stale LAN result cannot populate a newer menu.
                b.smbServersReady.emit(first + 1, [{'name': 'Ignored', 'address': '192.0.2.99'}], '')
                tick()
                assert options() == []
                server_result(first)
                assert options() == ['192.0.2.10', '192.0.2.20']
                assert not b.scans or b.scans[-1][0] != first
                key(Qt.Key_Down)
                key(Qt.Key_Return)
                assert w.property('smbDiscoveryStage') == 'shares' and options() == []
                assert b.scans[-1][1:] == ('192.0.2.20', '', '', 'smb3')
                share_result(b.scans[-1][0], '192.0.2.20')
                assert options() == ['Movies', 'TV Shows']
                # Select by mouse in the same list navigated by the remote.
                item = next(x for x in walk(sheet) if x.objectName() == 'choiceRow1' and x.isVisible())
                click(item)
                assert address.property('text') == '192.0.2.20/TV%20Shows'
                assert connect.hasActiveFocus() and not sheet.isVisible()
                assert not b.logins
                # Selecting a share never connects; only this explicit OK does.
                key(Qt.Key_Return)
                assert b.logins == [('smb', 'smb://192.0.2.20/TV%20Shows', '', '', 'smb3')]
                b.logins.clear()

            open_smb()
            address.setProperty('text', 'smb://192.0.2.10/Movies')
            username.setProperty('text', 'fixture-user')
            secret.setProperty('text', 'fixture-secret')
            assert secret.property('displayText') != 'fixture-secret'
            first = begin_mouse()
            assert b.scans[-1][1:] == ('192.0.2.20', '', '', 'smb3')
            server_result(first)
            assert options()[0] == 'Use entered server'
            key(Qt.Key_Return)
            # Selecting the existing, explicitly entered server may use its
            # credentials; automatic LAN discovery itself received no secrets.
            assert b.scans[-1][1:] == ('smb://192.0.2.10/Movies', 'fixture-user', 'fixture-secret', 'smb3')
            share_result(b.scans[-1][0], '192.0.2.10')
            assert secret.property('text') == 'fixture-secret'
            # Back returns to server selection. A different discovered host
            # receives no previous credentials and does not mutate the form.
            key(Qt.Key_Escape)
            assert w.property('smbDiscoveryStage') == 'servers'
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert b.scans[-1][1:] == ('192.0.2.20', '', '', 'smb3')
            assert address.property('text') == 'smb://192.0.2.10/Movies'
            assert username.property('text') == 'fixture-user' and secret.property('text') == 'fixture-secret'
            b.smbSharesReady.emit(b.scans[-1][0], [], 'Fixture access denied')
            tick()
            assert 'Fixture access denied' in sheet.property('description')
            assert 'will not be used for this server' in sheet.property('description')
            assert options() == [] and not b.logins
            key(Qt.Key_Return)  # No accidental Connect on an empty/error sheet.
            assert not b.logins and sheet.isVisible()
            key(Qt.Key_Escape)
            key(Qt.Key_Escape)
            assert not sheet.isVisible() and find.hasActiveFocus()
            assert address.property('text') == 'smb://192.0.2.10/Movies'
            assert username.property('text') == 'fixture-user' and secret.property('text') == 'fixture-secret'

            # A malformed or foreign share with the current valid ticket
            # cannot populate the credential-bearing form.
            first = begin_mouse()
            server_result(first)
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            ticket = b.scans[-1][0]
            b.smbSharesReady.emit(ticket, [None, {'name': 'Foreign', 'address': '192.0.2.99/Movies'}], '')
            tick()
            assert options() == [] and not w.property('smbSharePending')
            key(Qt.Key_Return)
            assert address.property('text') == 'smb://192.0.2.10/Movies'
            assert secret.property('text') == 'fixture-secret' and not b.logins
            # Selecting an actual valid share on the different host clears
            # original credentials only at the explicit selection boundary.
            key(Qt.Key_Escape)
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            share_result(b.scans[-1][0], '192.0.2.20')
            assert options() == ['Movies', 'TV Shows']
            key(Qt.Key_Return)
            assert address.property('text') == '192.0.2.20/Movies'
            assert not username.property('text') and not secret.property('text') and not b.logins

            # Choosing the same canonical discovered host retains credentials.
            address.setProperty('text', 'SMB://192.0.2.10/Movies')
            username.setProperty('text', 'fixture-user')
            secret.setProperty('text', 'fixture-secret')
            first = begin_mouse()
            server_result(first)
            key(Qt.Key_Down)  # manually entered row is first, same host second
            key(Qt.Key_Return)
            assert b.scans[-1][1:] == ('192.0.2.10', 'fixture-user', 'fixture-secret', 'smb3')
            share_result(b.scans[-1][0], '192.0.2.10')
            key(Qt.Key_Return)
            assert address.property('text') == '192.0.2.10/Movies'
            assert username.property('text') == 'fixture-user' and secret.property('text') == 'fixture-secret'
            assert not b.logins

            # An empty LAN scan allows manually entered host fallback.
            address.setProperty('text', '192.0.2.10')
            ticket = begin_mouse()
            b.smbServersReady.emit(ticket, [], '')
            tick()
            assert options() == ['Use entered server']
            key(Qt.Key_Return)
            assert b.scans[-1][1] == '192.0.2.10'
            share_ticket = b.scans[-1][0]
            count = b.cancellations
            assert w.remoteSpecial(int(Qt.Key_Back), False)
            tick()
            assert b.cancellations > count and w.property('smbDiscoveryStage') == 'servers'
            share_result(share_ticket, '192.0.2.10')
            assert options() == ['Use entered server']
            key(Qt.Key_Escape)
            ticket = begin_mouse()
            address.setProperty('text', '192.0.2.30')
            tick()
            assert not sheet.isVisible()
            server_result(ticket)
            assert not sheet.isVisible() and address.property('text') == '192.0.2.30'

            # Home and Search invalidate outstanding tickets and wipe any
            # typed credentials, even without an intervening Connect.
            for escape in ('raw-home', 'home', 'search'):
                open_smb()
                username.setProperty('text', 'fixture-user')
                secret.setProperty('text', 'fixture-secret')
                ticket = begin_mouse()
                if escape == 'raw-home':
                    key(Qt.Key_Home)
                elif escape == 'home':
                    b.homeRequested.emit()
                    tick()
                else:
                    b.searchRequested.emit('fixture')
                    tick()
                assert not sheet.isVisible() and w.property('mode') != 'networklogin'
                assert not username.property('text') and not secret.property('text')
                server_result(ticket)
                assert not sheet.isVisible()

            # NFS never gains the SMB discovery action.
            w.networkLoginPage('nfs')
            tick()
            assert not find.isVisible() and address.isVisible()
            assert not b.logins and not errors, errors
        finally:
            w.close()
            delete(e)
            b.close()
    print(
        'PASS: one SMB discovery menu at 4K NL/EN, guest/manual/credential-safe server and share selection, explicit Connect and stale-result cancellation.'
    )


if __name__ == '__main__':
    main()
