import os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=work,
        XDG_CACHE_HOME=work,
        XDG_DATA_HOME=work,
    )
    from PySide6.QtCore import Qt, QPointF, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from shiboken6 import delete
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend

    class TestBackend(Backend):
        @Slot()
        def startPlexPin(self):
            self.pin_calls += 1

    app = QGuiApplication([])
    b = TestBackend(allow_display=False)
    b.pin_calls = 0
    e = QQmlApplicationEngine()
    assert b.interfaceLanguage == 'en'
    e.setUiLanguage(b.interfaceLanguage)
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    try:
        e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
        assert e.rootObjects(), errors
        w = e.rootObjects()[0]

        def tick():
            QTest.qWait(120)
            app.processEvents()

        def key(k):
            QTest.keyClick(w, k)
            tick()

        def click(item):
            QTest.mouseClick(
                w,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint(),
            )
            tick()

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def button(name):
            return next(x for x in walk(w.contentItem()) if x.objectName() == name and x.isVisible())

        w.resize(1280, 720)
        tick()

        def visible_labels():
            return {
                x.property('text')
                for x in walk(w.contentItem())
                if x.isVisible() and x.metaObject().indexOfProperty('text') >= 0
            }

        assert 'Your movies and TV shows in one place.' in visible_labels()
        for tab, label in ((1, 'Movies'), (2, 'TV Shows')):
            w.activateTab(tab)
            tick()
            assert label in visible_labels(), (tab, visible_labels())
        b.setInterfaceLanguage('nl')
        e.setUiLanguage('nl')
        w.activateTab(0)
        tick()
        assert 'Je films en series op \u00e9\u00e9n plek.' in visible_labels()
        for tab, label in ((1, 'Films'), (2, 'Series')):
            w.activateTab(tab)
            tick()
            assert label in visible_labels()
        b.setInterfaceLanguage('en')
        e.setUiLanguage('en')
        w.activateTab(0)
        tick()
        backdrop = next(x for x in walk(w.contentItem()) if x.objectName() == 'welcomeBackdrop')
        assert backdrop.isVisible() and backdrop.implicitWidth() > 0
        img = w.grabWindow()
        assert not img.isNull()
        left = img.pixelColor(int(img.width() * 0.3), int(img.height() * 0.80))
        right = img.pixelColor(int(img.width() * 0.82), int(img.height() * 0.38))
        assert right.value() > 30 and right.value() > left.value() + 10, (left.name(), right.name())
        for name in ['plexMark', 'jellyfinMark']:
            mark = button(name)
            assert mark.width() == 82 and mark.height() == 82 and mark.implicitWidth() > 0
        assert (backdrop.implicitWidth(), backdrop.implicitHeight()) == (1920, 1080)
        w.resize(3840, 2160)
        tick()
        assert (backdrop.implicitWidth(), backdrop.implicitHeight()) == (3840, 2160)
        frame4k = w.grabWindow()
        assert (frame4k.width(), frame4k.height()) == (3840, 2160)
        for name in ('plexMark', 'jellyfinMark'):
            mark = button(name)
            assert (mark.implicitWidth(), mark.implicitHeight()) == (256, 256), name
            assert (mark.width(), mark.height()) == (82, 82), name
        w.resize(1280, 720)
        tick()
        assert (backdrop.implicitWidth(), backdrop.implicitHeight()) == (1920, 1080)
        for name in ['addPlex', 'addJellyfin']:
            tile = button(name)
            assert tile.width() == 168 and tile.height() == 106
        for tab in (0, 1, 2):
            w.activateTab(tab)
            tick()
            for name, expected in [('addPlex', 'plexlogin'), ('addJellyfin', 'login')]:
                click(button(name))
                assert w.property('mode') == expected, (tab, name)
                assert not backdrop.isVisible()
                key(Qt.Key_Escape)
                assert w.property('tab') == tab
        w.activateTab(1)
        w.setProperty('providerIndex', 0)
        tick()
        key(Qt.Key_Right)
        assert w.property('zone') == 'empty'
        key(Qt.Key_Return)
        assert w.property('mode') == 'plexlogin' and b.pin_calls == 0
        key(Qt.Key_Escape)
        key(Qt.Key_Right)
        key(Qt.Key_Return)
        assert w.property('mode') == 'login'
        assert b.pin_calls == 0
        assert not errors, errors
    finally:
        delete(e)  # Tear down bindings while hub is still alive.
        b.close()
    print(
        'PASS: backdrop renders, logos enlarged, button outlines unchanged; Plex and Jellyfin clicks on Home, Films, Series; remote navigation and back; no outbound login.'
    )
