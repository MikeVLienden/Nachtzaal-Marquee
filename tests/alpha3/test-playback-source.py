"""Verify the settings panel with real keyboard events and isolated preferences."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from app.main import Backend
from app.quality import Choice, Identity, Video, choose


def v(provider, width, height, hdr='', dv_only=False):
    return Choice(
        provider,
        provider,
        Identity('movie', {'imdb': 'tt123'}, 'Film', None, None, '', 80000, 0, ''),
        Video(width, height, 'hevc', 10, 100, hdr, dv_only),
        '/fixture',
        (),
    )


plex = v('plex', 3840, 2160, 'HDR10')
jf = v('jellyfin', 1920, 1080)
assert choose([jf, plex], 'jellyfin', preferred_source='auto') == plex
assert choose([jf, plex], 'jellyfin', preferred_source='jellyfin') == jf
assert choose([jf, plex], 'jellyfin', preferred_source='plex') == plex
assert choose([plex], 'jellyfin', preferred_source='jellyfin') == plex
assert choose([v('plex', 7680, 4320), jf], 'jellyfin', preferred_source='plex') == jf
assert choose([v('plex', 1920, 1080), jf], 'jellyfin', preferred_source='auto') == jf

app = QGuiApplication([])
backend = Backend()
if '--restart' not in sys.argv:
    backend.setInterfaceLanguage('nl')
# Exercise the dual-provider menu without connecting to any real media server.
empty_catalogue = SimpleNamespace(snap={}, refresh=lambda: None)
backend.catalogs.update(plex=empty_catalogue, jellyfin=empty_catalogue)
engine = QQmlApplicationEngine()
engine.setUiLanguage(backend.interfaceLanguage)
backend.changed.connect(
    lambda: (
        engine.setUiLanguage(backend.interfaceLanguage) if engine.uiLanguage() != backend.interfaceLanguage else None
    )
)
ctx = engine.rootContext()
for key, value in dict(hub=backend, windowed=True, filmOSPlayer=None, airPlayReceiver=None).items():
    ctx.setContextProperty(key, value)
engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[2] / 'app/qml/Main.qml')))
assert engine.rootObjects()
view = engine.rootObjects()[0]
menu = view.findChild(QQuickItem, 'sourcePreferenceSheet')
canvas = view.findChild(QQuickItem, 'canvas')


def press(key):
    QTest.keyClick(view, key)
    QTest.qWait(30)


def open_menu():
    for key, val in dict(mode='settings', tab=3, settingsSection=0, zone='settingsRows', pos=2).items():
        view.setProperty(key, val)
    canvas.forceActiveFocus()
    press(Qt.Key.Key_Return)
    assert menu.isVisible()


def pick(*keys):
    for key in keys:
        press(key)
    press(Qt.Key.Key_Return)
    assert not menu.isVisible()


if '--restart' not in sys.argv:
    assert backend.preferred == 'auto'
    assert view.property('settingSections').toVariant()[0]['rows'][2][1:] == [
        'Voorkeur Afspelen Content',
        'Kies Plex, Jellyfin of Automatisch als voorkeurskeuze.',
    ]
    open_menu()
    assert menu.property('options').toVariant() == ['Plex', 'Jellyfin', 'Automatisch']
    assert menu.property('selected') == 2 and 'beste beschikbare versie' in menu.property('description')
    press(Qt.Key.Key_Escape)
    assert not menu.isVisible() and backend.preferred == 'auto'
    open_menu()
    pick(Qt.Key.Key_Up, Qt.Key.Key_Up)
    assert backend.preferred == 'plex'
    open_menu()
    assert menu.property('selected') == 0
    pick(Qt.Key.Key_Down)
    assert backend.preferred == 'jellyfin'
    open_menu()
    pick(Qt.Key.Key_Down)
    assert backend.preferred == 'auto'
    open_menu()
    pick(Qt.Key.Key_Up, Qt.Key.Key_Up)
    assert backend.preferred == 'plex'
    with patch('app.main.save_session', side_effect=OSError('fixture permissions')):
        backend.setPreferred('jellyfin')
        assert backend.preferred == 'plex'
    backend.setInterfaceLanguage('en')
    assert json.loads(backend.cfg.with_name('preferences.json').read_text())['playbackSource'] == 'plex'
else:
    assert backend.preferred == 'plex' and backend.interfaceLanguage == 'en'
    backend.catalogs.pop('jellyfin')
    backend.changed.emit()
    assert view.property('settingSections').toVariant()[0]['hint'] == 'Link or manage your Plex and Jellyfin libraries.'
    backend.catalogs['jellyfin'] = empty_catalogue
    backend.changed.emit()
    open_menu()
    assert menu.property('heading') == 'Playback Source Preference'
    assert menu.property('options').toVariant() == ['Plex', 'Jellyfin', 'Automatic']
    assert menu.property('selected') == 0 and 'best available version' in menu.property('description')

backend.close()
engine.deleteLater()
app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
print(
    'PASS: source quality/priority, keyboard navigation and NL copy'
    if '--restart' not in sys.argv
    else 'PASS: fresh Marquee process restored source preference and English copy'
)
