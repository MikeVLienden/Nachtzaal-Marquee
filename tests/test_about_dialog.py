"""Real bilingual About dialog layout and dismissal; no servers or playback."""

import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from PySide6.QtCore import QPointF, Property, QUrl, Qt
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
        from app.film_os_player import FilmOSPlayer

        class FixtureBackend(Backend):
            @Property(bool, constant=True)
            def networkFilesAvailable(self):
                return self.files_enabled

        with (
            patch('app.film_os_player._hades_presentation', return_value=True),
            patch('app.film_os_player.AUDIO_CONFIG', Path(work) / 'hdmi-audio.json'),
        ):
            app = QGuiApplication([])
            for files_enabled in (True, False):
                backend = FixtureBackend(allow_display=False)
                backend.files_enabled = files_enabled
                player = FilmOSPlayer(str(Path(work) / 'unused-player.sock'))
                engine = QQmlApplicationEngine()
                for name, value in dict(hub=backend, windowed=True, filmOSPlayer=player).items():
                    engine.rootContext().setContextProperty(name, value)

                warnings = []
                engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
                engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
                assert engine.rootObjects(), warnings
                window = engine.rootObjects()[0]
                assert window.property('networkFiles') == files_enabled

                def key(code):
                    QTest.keyClick(window, code)
                    QTest.qWait(70)

                def named(parent, name):
                    item = parent.findChild(QQuickItem, name)
                    assert item is not None, name
                    return item

                def section_index():
                    sections = window.property('settingSections').toVariant()
                    return next(i for i, section in enumerate(sections) if section.get('key') == 'about')

                def open_about():
                    window.activateTab(window.property('settingsTab'))
                    window.enterContent()
                    for _ in range(section_index()):
                        key(Qt.Key_Down)
                    assert window.property('settingsSection') == section_index()
                    key(Qt.Key_Right)
                    key(Qt.Key_Return)
                    assert dialog.isVisible()

                dialog = named(window, 'infoDialog')
                try:
                    for width, height in ((1280, 720), (3840, 2160)):
                        window.resize(width, height)
                        QTest.qWait(100)
                        for lang in ('en', 'nl'):
                            backend.setInterfaceLanguage(lang)
                            engine.setUiLanguage(lang)
                            open_about()
                            panel = named(dialog, 'dialogPanel')
                            heading = named(dialog, 'dialogHeading')
                            body = named(dialog, 'dialogExplanation')
                            credit_box = named(dialog, 'dialogAttribution')
                            credit = named(dialog, 'dialogAttributionText')
                            button = named(dialog, 'dialogConfirm')
                            assert credit_box.isVisible() and credit_box.property('radius') > 0
                            assert credit.property('font').pixelSize() < body.property('font').pixelSize()
                            assert credit.property('font').pixelSize() >= 18
                            assert all(token in body.property('text') for token in ('Plex', 'Jellyfin', 'Hades'))
                            assert ('SMB/NFS' in body.property('text')) == files_enabled
                            assert 'CC BY-NC 4.0' not in body.property('text')
                            assert all(
                                token in credit.property('text')
                                for token in ('OMDb API', 'Brian Fritz', 'CC BY-NC 4.0')
                            )
                            if lang == 'en':
                                assert heading.property('text') == 'Marquee for Nachtzaal'
                                expected = (
                                    'local SMB/NFS libraries'
                                    if files_enabled
                                    else 'Marquee brings your Plex and Jellyfin libraries together on Nachtzaal.'
                                )
                                assert expected in body.property('text')
                                assert 'non-commercial use only' in credit.property('text')
                                assert button.property('text') == 'Got it'
                            else:
                                assert heading.property('text') == 'Marquee voor Nachtzaal'
                                expected = (
                                    'lokale bibliotheken via SMB/NFS'
                                    if files_enabled
                                    else 'Marquee brengt je Plex- en Jellyfin-bibliotheken samen op Nachtzaal.'
                                )
                                assert expected in body.property('text')
                                assert 'alleen niet-commercieel gebruik' in credit.property('text')
                                assert button.property('text') == 'Begrepen'
                            for item in (heading, body, credit):
                                assert item.property('contentWidth') <= item.width() + 1
                                assert item.property('contentHeight') <= item.height() + 1
                            assert panel.height() <= dialog.height() and panel.width() <= dialog.width()
                            for item in (heading, body, credit_box, button):
                                start = item.mapToItem(panel, QPointF(0, 0))
                                end = item.mapToItem(panel, QPointF(item.width(), item.height()))
                                assert 0 <= start.x() < end.x() <= panel.width() + 1
                                assert 0 <= start.y() < end.y() <= panel.height() + 1
                            assert (
                                credit_box.mapToItem(panel, QPointF(0, credit_box.height())).y()
                                < button.mapToItem(panel, QPointF(0, 0)).y()
                            )

                            # Remote confirmation and pointer confirmation use the
                            # actual visible dialog button and restore settings focus.
                            key(Qt.Key_Return)
                            assert not dialog.isVisible() and window.property('zone') == 'settingsRows'
                            open_about()
                            point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
                            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point.toPoint())
                            QTest.qWait(70)
                            assert not dialog.isVisible() and window.property('zone') == 'settingsRows'

                            # The reusable information dialog must never retain About's
                            # attribution when a different help card is opened.
                            window.settingsAction(25)
                            QTest.qWait(70)
                            assert dialog.isVisible() and not credit_box.isVisible() and not credit.property('text')
                            key(Qt.Key_Escape)
                            assert not dialog.isVisible()
                    assert not warnings, warnings
                finally:
                    window.close()
                    delete(engine)
                    player.shutdown()
                    backend.close()
    print(
        'PASS: bilingual About copy, Hades information and licensed attribution; 720p/4K bounds, remote/pointer confirmation and no stale credit.'
    )


if __name__ == '__main__':
    main()
