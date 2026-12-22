"""Switch the live Nachtzaal UI via Settings, persist it, keep playback preferences."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QUrl, Qt, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app.core import load_session

    class Demo(Backend):
        @Slot()
        def home(self):
            film = dict(
                id='p_301', type='Movie', title='Originele titel', overview='Nederlandse metadata', sub='2026 · 91 min'
            )
            self.homeLoaded.emit(
                [
                    dict(key='resume', title='Verder kijken', items=[film]),
                    dict(key='films', title='Nieuw in films', items=[film]),
                ]
            )

    app = QGuiApplication([])
    b = Demo(allow_display=False)
    b.catalogs = {'fixture': None}
    b.setPref('subtitle', 'manual')
    e = QQmlApplicationEngine()
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    e.setUiLanguage(b.interfaceLanguage)
    b.changed.connect(lambda: e.setUiLanguage(b.interfaceLanguage) if e.uiLanguage() != b.interfaceLanguage else None)
    warnings = []
    e.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]

    def walk(item):
        yield item
        for c in item.childItems():
            yield from walk(c)

    def texts():
        return {x.property('text') for x in walk(w.contentItem()) if x.isVisible() and x.property('text')}

    def tap(key):
        QTest.keyClick(w, key)
        QTest.qWait(80)

    K = Qt.Key
    try:
        QTest.qWait(100)
        assert w.title() == 'Nachtzaal' and 'Verder kijken' in texts(), texts()
        w.activateTab(5)
        QTest.qWait(80)
        tap(K.Key_Right)
        tap(K.Key_Down)
        tap(K.Key_Right)
        tap(K.Key_Down)
        tap(K.Key_Down)
        tap(K.Key_Return)
        assert 'Interfacetaal' in texts() and 'Nederlands' in texts() and 'English' in texts(), texts()
        tap(K.Key_Down)
        tap(K.Key_Return)
        QTest.qWait(150)
        assert b.interfaceLanguage == 'en' and b.subtitlePolicy == 'manual'
        assert 'Settings' in texts() and 'Interface language' in texts(), texts()
        assert 'Subtitles at startup' in texts()
        w.activateTab(0)
        QTest.qWait(150)
        assert 'Continue watching' in texts() and 'Originele titel' in texts() and 'Nederlandse metadata' in texts(), (
            texts()
        )
        tap(K.Key_Right)
        tap(K.Key_Down)
        tap(K.Key_Return)
        assert 'Directed by: ' not in texts() and 'Play' in texts() and 'Back' in texts(), texts()
        w.activateTab(5)
        w.settingsAction(16)
        QTest.qWait(100)
        assert w.property('infoHeading') == 'Nachtzaal' and 'Our Linux player uses FFmpeg' in w.property('infoBody')
        tap(K.Key_Escape)
        again = Backend(allow_display=False)
        assert again.interfaceLanguage == 'en' and again.subtitlePolicy == 'manual'
        again.close()
        w.settingsAction(19)
        QTest.qWait(70)
        tap(K.Key_Up)
        tap(K.Key_Return)
        QTest.qWait(120)
        assert b.interfaceLanguage == 'nl' and b.subtitlePolicy == 'manual' and 'Instellingen' in texts(), texts()
        assert load_session(b.cfg.parent / 'preferences.json')['interfaceLanguage'] == 'nl'
        assert not warnings, warnings
        print(
            'PASS: Nachtzaal branding; Dutch/English choice via remote; live settings, home and detail labels; persisted choice; metadata/subtitle language preserved.'
        )
    finally:
        w.close()
        e.deleteLater()
        app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
        b.catalogs.clear()
        b.close()
