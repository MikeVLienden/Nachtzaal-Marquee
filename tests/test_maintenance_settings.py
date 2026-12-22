"""Exercise the actual settings pages and power dialog; never execute maintenance or power."""

import os
from pathlib import Path
import tempfile
from subprocess import run
import sys

from PySide6.QtCore import QEvent, Qt, QUrl, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest


def until(ready):
    for _ in range(100):
        if ready():
            return
        QTest.qWait(20)
    raise AssertionError('Expected UI state was not reached')


def smoke(app, enabled, work):
    # Import the application only after the standalone runner has set its isolated
    # XDG paths. No test can accidentally read or write a real Marquee profile.
    from app.main import Backend

    class FixtureBackend(Backend):
        def __init__(self):
            super().__init__(allow_display=False)
            self.calls = []

        @Slot(str, str)
        def maintenanceRun(self, action, argument):
            self.calls.append((action, argument))
            rows = [{'tag': 'v99.0.0', 'beta': False}] if action == 'versions' else []
            self.maintenanceDone.emit(action, rows, '')

    if enabled:
        os.environ['NACHTZAAL_UI_RESTART'] = '1'
    else:
        os.environ.pop('NACHTZAAL_UI_RESTART', None)
    backend = FixtureBackend()
    assert backend.cfg.is_relative_to(Path(work))
    engine = QQmlApplicationEngine()
    for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
        engine.rootContext().setContextProperty(name, value)
    backend.setInterfaceLanguage('en')
    engine.setUiLanguage('en')
    errors = []
    engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    root = Path(__file__).resolve().parents[1]
    engine.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    assert engine.rootObjects(), errors
    window = engine.rootObjects()[0]
    window.resize(1280, 720)

    def press(key):
        QTest.keyClick(window, key)
        QTest.qWait(50)

    def sections():
        return window.property('settingSections').toVariant()

    def visible_text(item, expected):
        if item.isVisible() and item.property('text') == expected:
            return True
        return any(visible_text(child, expected) for child in item.childItems())

    def visible(name):
        item = window.findChild(QQuickItem, name)
        return item is not None and item.isVisible()

    key = Qt.Key
    try:
        until(lambda: sections()[1]['title'] == 'Settings')
        expected = ['Servers', 'Settings']
        if enabled:
            expected += ['Backup & Restore', 'Software Updates']
        expected += ['Metadata Scraper Settings', 'About Marquee']
        assert [s['title'] for s in sections()] == expected
        assert {r[0] for r in sections()[1]['rows']}.isdisjoint({26, 27, 28})
        window.activateTab(3)
        assert window.property('mode') == 'settings'
        window.enterContent()
        assert window.property('zone') == 'content'
        if enabled:
            assert [r[0] for r in sections()[2]['rows']] == [26, 27]
            assert [r[0] for r in sections()[3]['rows']] == [28]
            press(key.Key_Down)
            press(key.Key_Down)
            assert window.property('settingsSection') == 2
            press(key.Key_Return)
            until(lambda: visible_text(window.contentItem(), 'Create Backup'))
            press(key.Key_Return)
            until(lambda: visible('backupPasswordDialog'))
            assert visible('profileBackupRepeat')
            press(key.Key_Escape)
            until(lambda: not visible('backupPasswordDialog'))
            press(key.Key_Down)
            press(key.Key_Return)
            until(lambda: visible('backupPasswordDialog'))
            assert not visible('profileBackupRepeat')
            press(key.Key_Escape)
            press(key.Key_Left)
            press(key.Key_Down)
            assert window.property('settingsSection') == 3
            press(key.Key_Right)
            until(lambda: visible_text(window.contentItem(), 'Update Marquee'))
            press(key.Key_Return)
            until(lambda: visible('updateChannels'))
            assert backend.calls == [('versions', '')]
            press(key.Key_Return)
            until(lambda: visible('updateVersions'))
            press(key.Key_Return)
            until(lambda: visible('updateConfirm'))
            press(key.Key_Escape)
            until(lambda: not visible('updateConfirm'))
            assert backend.calls == [('versions', '')]
            assert window.property('settingsSection') == 3
        else:
            assert not backend.calls
            assert not any(r[0] in (26, 27, 28) for s in sections() for r in s['rows'])
        # Navigate to About after the feature-dependent sections; the route
        # must work regardless of how many settings pages are present.
        if window.property('zone') == 'settingsRows':
            press(key.Key_Left)
        for _ in range(len(expected)):
            press(key.Key_Down)
        assert sections()[window.property('settingsSection')]['key'] == 'about'
        press(key.Key_Return)
        press(key.Key_Return)
        until(lambda: visible_text(window.contentItem(), 'Marquee for Nachtzaal'))
        press(key.Key_Escape)
        window.selectHeader(window.property('powerIndex'), True)
        until(lambda: visible('powerDialog'))
        assert window.findChild(QQuickItem, 'powerDialog').property('extraLabel') == 'Shutdown'
        press(key.Key_Escape)
        backend.setInterfaceLanguage('nl')
        engine.setUiLanguage('nl')
        until(lambda: sections()[1]['title'] == 'Instellingen')
        if enabled:
            assert sections()[2]['title'] == 'Back-up & Herstel'
            assert sections()[3]['title'] == 'Software-updates'
        assert window.findChild(QQuickItem, 'powerDialog').property('extraLabel') == 'Uitschakelen'
        assert not [m for m in errors if any(x in m for x in ('TypeError', 'ReferenceError', 'Binding loop'))], errors
    finally:
        window.close()
        engine.deleteLater()
        app.sendPostedEvents(engine, QEvent.DeferredDelete)
        backend.close()


def test_maintenance_sections():
    # Also support a targeted pytest invocation without importing QML/Qt
    # into another suite's GUI application or global settings.
    root = Path(__file__).resolve().parents[1]
    run(
        [sys.executable, str(Path(__file__).resolve())],
        cwd=root,
        env=dict(os.environ, PYTHONPATH=str(root)),
        check=True,
        timeout=90,
    )


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as work:
        os.environ.update(
            QT_QPA_PLATFORM='offscreen',
            QT_QUICK_BACKEND='software',
            XDG_CONFIG_HOME=work,
            XDG_CACHE_HOME=work,
            XDG_DATA_HOME=work,
            XDG_RUNTIME_DIR=work,
        )
        app = QGuiApplication([])
        smoke(app, True, work)
        smoke(app, False, work)
    print('PASS: independent maintenance pages, remote navigation, updater chooser, and localized Shutdown.')
