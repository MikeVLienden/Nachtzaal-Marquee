"""Run via dbus-run-session with QT_QPA_PLATFORM=offscreen. No live accounts / devices."""

import os, tempfile, sys, json, time, subprocess
from pathlib import Path

tmp = tempfile.TemporaryDirectory()
os.environ.update(XDG_CONFIG_HOME=tmp.name, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QUrl, QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend
from app.core import config_path, save_session
from test_core import server


def poll(f, ms=3500):
    stop = time.monotonic() + ms / 1000
    while time.monotonic() < stop:
        app.processEvents()
        if f():
            return
        QTest.qWait(20)
    assert f(), 'Timed out'


h, url = server()
cfg = config_path()
save_session(cfg, {'server': url, 'uid': 'a', 'token': 'one', 'name': 'Fixture'})
save_session(cfg.parent / 'plex.json', {'server': url, 'token': 'two'})
marker = cfg.parent / 'focus-count'
save_session(
    cfg.parent / 'apps.json',
    {
        'commands': {'chiaki': ['/bin/sleep', '1.4']},
        'focusCommand': [sys.executable, '-c', 'open(__import__("sys").argv[1],"a").write("f")', str(marker)],
    },
)
app = QGuiApplication([])
b = Backend()
eng = QQmlApplicationEngine()
eng.rootContext().setContextProperty('hub', b)
eng.rootContext().setContextProperty('windowed', True)
eng.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
assert eng.rootObjects()
w = eng.rootObjects()[0]


def val(name):
    return w.property(name)


def key(k):
    QTest.keyClick(w, k)
    app.processEvents()


poll(lambda: not val('busy'))
assert val('mode') == 'home' and val('zone') == 'header'
key(Qt.Key_Left)
key(Qt.Key_Down)
assert val('tab') == 1
poll(lambda: not val('busy'))
key(Qt.Key_Right)
assert val('zone') == 'filters'
key(Qt.Key_Down)
key(Qt.Key_Return)
assert val('mode') == 'detail'
key(Qt.Key_Back)
key(Qt.Key_Up)
key(Qt.Key_Left)
assert val('zone') == 'header'
for _ in range(3):
    key(Qt.Key_Down)
assert val('tab') == 4
key(Qt.Key_Right)
key(Qt.Key_Right)
key(Qt.Key_Return)
poll(lambda: bool(b.activeExternal))
assert b.activeExternal == 'chiaki'


# The same receiver invoked by the G20S router, over an actual private test D-Bus.
def rpc(method, *argv):
    p = subprocess.Popen(
        [
            'gdbus',
            'call',
            '--session',
            '--dest',
            'nl.tapvaro.Marquee',
            '--object-path',
            '/Marquee',
            '--method',
            'nl.tapvaro.Marquee.' + method,
            *argv,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    poll(lambda: p.poll() is not None)
    out, err = p.communicate()
    assert p.returncode == 0, (out, err)
    return b'true' in out


assert not rpc('IsPlaying') and rpc('GameActive')
assert rpc('RequestReturn')
poll(lambda: marker.exists() and marker.read_text() == 'f')
assert val('returnPrompt') and val('returnChoice') == 0
key(Qt.Key_Right)
key(Qt.Key_Return)
assert not val('returnPrompt')
poll(lambda: not b.activeExternal)
assert val('tab') == 4  # unsupported sleep stub exits naturally; real G20S close has its own lifecycle test
poll(lambda: marker.read_text() == 'ff')
assert not rpc('GameActive')
key(Qt.Key_Back)
assert val('tab') == 0
assert not rpc('Search', '   ')
assert rpc('Search', 'Alien')
box = w.findChild(QObject, 'search')
assert box.property('text') == 'Alien' and val('mode') == 'search'
poll(lambda: not val('busy'))
assert any(x['title'] == 'Alien' for x in val('listing'))
assert any(path == '/search' for path, _, _ in h.calls)
poll(lambda: marker.read_text() == 'fff')
# A second query with shell-like punctuation stays opaque text, never an executable.
q = '$(false); <Alien>'
assert rpc('Search', q) and box.property('text') == q
poll(lambda: not val('busy'))
h.shutdown()
h.server_close()
b.close()
print('OK native dual-source Home → Films → title → Games → Chiaki stub → D-Bus Home → OK → Back')
