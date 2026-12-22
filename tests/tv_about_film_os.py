"""Verify the settings copy without accessing a server or invoking sign-out."""

import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend

    class Demo(Backend):
        @Slot()
        def home(self):
            pass

    app = QGuiApplication([])
    backend = Demo(allow_display=False)
    backend.catalogs = {'plex': None, 'jellyfin': None}
    e = QQmlApplicationEngine()
    for k, v in [('hub', backend), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    def texts():
        return {x.property('text') for x in walk(w.contentItem()) if x.isVisible() and x.property('text')}

    def rd(k):
        obj = w.property(k)
        return obj.toVariant() if hasattr(obj, 'toVariant') else obj

    try:
        w.activateTab(5)
        QTest.qWait(120)
        sections = rd('settingSections')
        servers = {r[0]: r for r in sections[0]['rows']}
        assert servers[7][1:] == ['Afmelden bij Jellyfin', '']
        assert servers[8][1:] == ['Afmelden bij Plex', '']
        assert sections[4]['rows'][0][1:] == ['Over deze versie', '']
        w.setProperty('settingsSection', 4)
        QTest.qWait(120)
        assert 'Je thuisbioscoop, gebouwd voor Linux.' in texts()
        w.settingsAction(16)
        QTest.qWait(120)
        assert rd('infoHeading') == 'Nachtzaal'
        assert rd('infoBody') in texts()
        assert all(
            t in rd('infoBody') for t in ('FFmpeg', 'PyAV', 'zonder Kodi', 'nog niet op echte hardware geverifieerd')
        )
        assert not any(b in rd('infoBody') for b in ('Beelink', 'Bazzite', 'Coverloft'))
        assert not errors, errors
        print(
            'PASS: no sign-out/version sublabels; Film-OS copy shown in the About dialog, hardware status accurately marked.'
        )
    finally:
        w.close()
        e.deleteLater()
        app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
        backend.catalogs.clear()
        backend.close()
