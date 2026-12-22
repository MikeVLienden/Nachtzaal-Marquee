"""Opening a series in each language, and stopping a title before it has started."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

from app import main as main_code
from app.quality import Choice, Identity, Video

app = QGuiApplication.instance() or QGuiApplication([])
QML = os.path.join(os.path.dirname(main_code.__file__), 'qml', 'Main.qml')


class BrowseAndStop(unittest.TestCase):
    def setUp(self):
        self.backend = main_code.Backend()
        self.engine = QQmlApplicationEngine()
        for name, value in dict(hub=self.backend, windowed=True, filmOSPlayer=None).items():
            self.engine.rootContext().setContextProperty(name, value)
        self.engine.load(QUrl.fromLocalFile(QML))
        self.window = self.engine.rootObjects()[0]

    def tearDown(self):
        # The QML tree must go before the backend its bindings refer to.
        self.window.close()
        self.engine.deleteLater()
        QTest.qWait(20)
        self.backend.close()

    def test_series_opens_its_seasons_in_every_language(self):
        row = {'id': 'p_1', 'type': 'Series', 'title': 'Serie', 'copies': ['p_1']}
        for language in ('en', 'nl'):
            with self.subTest(language=language):
                self.backend.setInterfaceLanguage(language)
                self.engine.setUiLanguage(language)
                self.window.activateTab(2)
                self.window.openItem(row)
                self.assertEqual((self.window.property('mode'), self.window.property('group')), ('grid', 'children'))
                self.window.setProperty('listing', [row])
                self.window.setProperty('zone', 'content')
                self.assertIn('p_1', self.window.property('previewKey'))

    def test_title_stopped_before_it_starts_does_not_block_maintenance(self):
        choice = Choice(
            'plex',
            '1',
            Identity('movie', {}, 'Film', None, None, '', 1000, 0, ''),
            Video(1920, 1080, 'h264', 8, 1000, 'SDR'),
            '/library/parts/1/film.mkv',
            (),
        )
        self.backend.catalogs = {'plex': SimpleNamespace(c=object())}
        self.backend.relays = {'plex': SimpleNamespace(asset=lambda *_: 'http://127.0.0.1:9/film', close=lambda: None)}
        notes = []
        self.backend.maintenanceDone.connect(lambda action, rows, note: notes.append(note))
        seen = []

        def stop_during_startup(*_):
            # Runs after the QML handler, before the player can load or fail.
            seen.append(
                (self.window.property('playback'), self.window.property('started'), self.backend.playing is not None)
            )
            self.window.stopPlay()

        self.backend.playReady.connect(stop_during_startup)
        with patch.object(main_code, 'resolve_quality', return_value=(choice, 'Film', 0)):
            self.backend.preparePlay('p_1')
            for _ in range(250):
                if seen:
                    break
                QTest.qWait(20)
        self.assertEqual(seen, [(True, False, True)])
        self.assertIsNone(self.backend.playing)
        with (
            patch.dict(os.environ, NACHTZAAL_UI_RESTART='1'),
            patch.object(main_code.releases, 'configured_repo', return_value='owner/repo'),
            patch.object(main_code.releases, 'versions', return_value=[]),
        ):
            self.backend.maintenanceRun('versions', '')
            for _ in range(100):
                if notes:
                    break
                QTest.qWait(20)
        self.assertEqual(notes, [''])


if __name__ == '__main__':
    unittest.main()
