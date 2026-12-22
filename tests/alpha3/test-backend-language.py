"""Run the real Marquee settings and Quick Connect controls without a media server."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QEvent, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from app.i18n import UserMessage, message
from app.main import Backend
from app.pairing import PLEX_CONNECTION_ERRORS


def until(ready):
    for _ in range(100):
        if ready():
            return
        QTest.qWait(20)
    raise AssertionError('Marquee did not reach expected state')


with tempfile.TemporaryDirectory(prefix='marquee-language-test-') as work:
    os.environ.update(XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work, XDG_DATA_HOME=work, XDG_RUNTIME_DIR=work)
    app = QGuiApplication([])
    backend = Backend()
    engine = QQmlApplicationEngine()
    for key, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
        engine.rootContext().setContextProperty(key, value)
    engine.setUiLanguage(backend.interfaceLanguage)
    backend.changed.connect(
        lambda: (
            engine.setUiLanguage(backend.interfaceLanguage)
            if engine.uiLanguage() != backend.interfaceLanguage
            else None
        )
    )
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[2] / 'app/qml/Main.qml')))
    assert engine.rootObjects()
    view = engine.rootObjects()[0]

    def tap(key):
        QTest.keyClick(view, key)
        QTest.qWait(30)

    def shown_language(expected):
        view.activateTab(3)
        view.setProperty('settingsSection', 1)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def visible():
            return any(item.isVisible() and item.property('text') == expected for item in walk(view.contentItem()))

        until(visible)

    def invalid_server(expected):
        view.loginPage()
        address = view.findChild(QQuickItem, 'serverAddress')
        assert address is not None
        address.setProperty('text', 'file:///never-opened')
        quick = next(
            i
            for i in view.findChildren(QQuickItem)
            if i.isVisible()
            and i.objectName() == 'jellyfinQuickConnect'
            and i.metaObject().indexOfSignal('clicked()') != -1
        )
        assert quick.property('text') == 'Quick Connect'
        quick.forceActiveFocus()
        tap(Qt.Key.Key_Return)
        until(lambda: view.property('message') == expected)

    try:
        assert backend.interfaceLanguage == 'en'
        assert view.property('providerUnlinkedLabel') == 'Not Connected · Link Account'
        assert view.property('languageTitle') == 'Language'
        shown_language('English')
        backend.setInterfaceLanguage('nl')
        until(lambda: view.property('providerUnlinkedLabel') == 'Niet Verbonden · Account Koppelen')
        assert view.property('languageTitle') == 'Taal'
        shown_language('Nederlands')
        invalid_server('Gebruik het volledige http(s)-adres van je mediaserver.')
        view.activateTab(3)
        view.settingsAction(19)
        tap(Qt.Key.Key_Down)
        tap(Qt.Key.Key_Return)
        until(lambda: backend.interfaceLanguage == 'en' and view.property('languageTitle') == 'Language')
        shown_language('English')
        invalid_server('Enter your media server’s full HTTP or HTTPS address.')
        backend.failed.emit('plexChoice', backend.message(PLEX_CONNECTION_ERRORS['tls']))
        assert backend.plexDiagnostic == 'tls'
        assert view.property('plexChoiceError') == backend.message(PLEX_CONNECTION_ERRORS['tls'])
        assert (
            backend.errorMessage(UserMessage('Server antwoordde met HTTP %1.', 429), '') == 'Server returned HTTP 429.'
        )
        assert (
            backend.errorMessage(ValueError('secret fixture data'), 'De toepassing kon niet starten.')
            == 'Could not start the application.'
        )
        assert message('nl', 'Eerste %1, tweede %2.', '%2', 'waarde') == 'Eerste %2, tweede waarde.'
        print('PASS: live NL/EN switch, typed Quick Connect validation, localized Plex diagnostics, safe placeholders')
    finally:
        backend.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
