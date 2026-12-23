"""A remote alone can enter and cancel credentials in each real account form."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        from app.main import Backend

        class FixtureBackend(Backend):
            def __init__(self):
                super().__init__(allow_display=False)
                self.network_calls = []

            @Slot()
            def home(self):
                self.homeLoaded.emit([])

            @Slot(str, result='QVariantMap')
            def networkSettings(self, provider):
                if provider == 'nfs':
                    return {'url': 'nfs://192.0.2.10/Movies', 'protocol': '3'}
                return {'url': 'smb://192.0.2.10/Movies', 'protocol': 'smb3'}

            @Slot(str, str, str, str, str)
            def networkLogin(self, provider, url, user, password, protocol):
                self.network_calls.append((provider, url, user, password, protocol))

        app = QGuiApplication([])
        backend = FixtureBackend()
        backend.setInterfaceLanguage('en')
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
            engine.rootContext().setContextProperty(name, value)
        engine.setUiLanguage('en')
        errors = []
        engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), errors
        window = engine.rootObjects()[0]
        window.resize(1280, 720)

        def tick():
            QTest.qWait(40)

        def key(code):
            QTest.keyClick(window, code)
            tick()

        def visible(name):
            matches = [x for x in window.findChildren(QQuickItem, name) if x.isVisible()]
            assert len(matches) == 1, (name, len(matches))
            return matches[0]

        def edit_field(name, masked, initial=''):
            field = visible(name)
            assert field.hasActiveFocus(), name
            field.setProperty('text', initial)
            key(Qt.Key_Select)
            board = visible('tvFieldKeyboard')
            assert board.hasActiveFocus() and board.property('masked') == masked
            key(Qt.Key_Return)  # q
            assert board.property('draft') == initial + 'q'
            display = visible('tvKeyboardPreview').property('text')
            assert (display == initial + 'q') != masked
            # Navigate to Done using only arrows and OK, no form submission.
            for _ in range(3):
                key(Qt.Key_Down)
            for _ in range(5):
                key(Qt.Key_Right)
            key(Qt.Key_Return)
            assert not board.isVisible() and field.hasActiveFocus(), name
            assert field.property('text') == initial + 'q'
            assert board.property('draft') == '' and board.property('target') is None
            # Reopen, enter a character, cancel with the remote's Back.
            key(Qt.Key_Return)
            key(Qt.Key_Return)
            key(Qt.Key_Back)
            assert not board.isVisible() and field.property('text') == initial + 'q'

        try:
            tick()
            window.loginPage()
            tick()
            edit_field('serverAddress', False, 'http://')
            key(Qt.Key_Down)
            edit_field('username', False)
            key(Qt.Key_Down)
            edit_field('password', True)
            key(Qt.Key_Down)
            assert visible('jellyfinLogin').hasActiveFocus()
            window.activateTab(0)
            window.plexLoginPage()
            tick()
            edit_field('plexServerAddress', False)
            key(Qt.Key_Down)
            edit_field('plexServerToken', True)
            window.activateTab(0)
            window.networkLoginPage('smb')
            tick()
            assert visible('networkAddress').property('text') == '192.0.2.10/Movies'
            assert visible('networkAddress').property('placeholderText') == '192.168.1.1/Movies'
            assert visible('networkLogin').property('text') == 'Connect'
            edit_field('networkAddress', False, '192.0.2.10/Movies')
            key(Qt.Key_Down)
            edit_field('networkUser', False)
            key(Qt.Key_Down)
            edit_field('networkPassword', True)
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.network_calls[-1] == ('smb', 'smb://192.0.2.10/Moviesq', 'q', 'q', 'smb3')
            # Full scheme accepted as well; empty credentials are forwarded for guest access.
            window.activateTab(0)
            window.networkLoginPage('smb')
            tick()
            visible('networkAddress').setProperty('text', 'smb://192.0.2.10/Movies')
            visible('networkUser').setProperty('text', '')
            visible('networkPassword').setProperty('text', '')
            for _ in range(4):
                key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.network_calls[-1] == ('smb', 'smb://192.0.2.10/Movies', '', '', 'smb3')
            backend.network_calls.clear()
            window.activateTab(0)
            window.networkLoginPage('nfs')
            tick()
            address = visible('networkAddress')
            assert address.property('text') == '192.0.2.10/Movies'
            assert address.property('placeholderText') == '192.168.1.1/Movies'
            assert visible('networkLogin').property('text') == 'Connect'
            edit_field('networkAddress', False, '192.0.2.10/Movies')
            key(Qt.Key_Down)
            assert visible('networkProtocolButton').hasActiveFocus()
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.network_calls == [('nfs', 'nfs://192.0.2.10/Moviesq', '', '', '3')]
            # Pasting a complete URL must not duplicate the scheme.
            window.activateTab(0)
            window.networkLoginPage('nfs')
            tick()
            visible('networkAddress').setProperty('text', 'nfs://192.0.2.10/Movies')
            key(Qt.Key_Down)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert backend.network_calls[-1] == ('nfs', 'nfs://192.0.2.10/Movies', '', '', '3')
            # Linked SMB/NFS forms have the same direct Down navigation from
            # Connect and Back. Opening and cancelling the dialog changes no link.
            for provider, steps in (('smb', 4), ('nfs', 2)):
                window.activateTab(0)
                backend.catalogs = {provider: None}
                backend.changed.emit()
                window.networkLoginPage(provider)
                tick()
                for _ in range(steps):
                    key(Qt.Key_Down)
                assert visible('networkLogin').hasActiveFocus()
                key(Qt.Key_Down)
                assert visible('networkSignOut').hasActiveFocus()
                key(Qt.Key_Up)
                assert visible('networkBack').hasActiveFocus()
                key(Qt.Key_Down)
                assert visible('networkSignOut').hasActiveFocus()
                key(Qt.Key_Return)
                assert visible('networkLogoutDialog').property('choice') == 0
                key(Qt.Key_Escape)
                assert provider in backend.catalogs
            backend.catalogs = {}
            backend.changed.emit()
            # Dedicated Back is intercepted before Qt's key handlers. It must
            # close just the nested Scraper keyboard, not the Scraper dialog.
            window.activateTab(3)
            window.settingsAction(32)
            tick()
            key(Qt.Key_Right)
            key(Qt.Key_Down)
            key(Qt.Key_Return)
            key(Qt.Key_Down)
            api = visible('metadataApiKey')
            api.setProperty('text', 'fake-key')
            key(Qt.Key_Return)
            board = visible('tvFieldKeyboard')
            key(Qt.Key_Return)
            assert window.remoteSpecial(int(Qt.Key_Back), False)
            tick()
            assert not board.isVisible() and visible('metadataSettings').isVisible()
            assert api.hasActiveFocus() and api.property('text') == 'fake-key'
            assert window.remoteSpecial(int(Qt.Key_Back), False)
            tick()
            assert not api.isVisible()
            # Close/reopen via a navigation route without saving any credentials.
            window.activateTab(0)
            window.loginPage()
            tick()
            key(Qt.Key_Return)
            board = visible('tvFieldKeyboard')
            key(Qt.Key_Return)
            window.remoteSearch('never submit this')
            tick()
            assert not board.isVisible() and board.property('draft') == ''
            assert not [m for m in errors if any(x in m for x in ('TypeError', 'ReferenceError', 'Binding loop'))], (
                errors
            )
        finally:
            window.close()
            delete(engine)
            backend.close()
    print('PASS: Jellyfin, Plex, SMB, NFS remote input, masking, Done, cancellation and navigation.')


if __name__ == '__main__':
    main()
