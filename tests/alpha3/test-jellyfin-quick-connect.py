"""Drive the real Marquee settings screen against a disposable Jellyfin fixture."""

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QEvent, QPoint, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from app.main import Backend

approve = threading.Event()
requests = []


class JellyfinFixture(BaseHTTPRequestHandler):
    def respond(self):
        path = urlsplit(self.path)
        requests.append((self.command, path.path))
        payload = (
            json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if int(self.headers.get('Content-Length', 0))
            else {}
        )
        if path.path == '/Sessions/Logout':
            assert self.command == 'POST'
            assert 'Token="fake-token"' in self.headers['Authorization']
            self.send_response(204)
            self.end_headers()
            return
        if path.path == '/QuickConnect/Initiate':
            assert self.command == 'POST'
            result = {'Code': '654321', 'Secret': 'test-secret'}
        elif path.path == '/QuickConnect/Connect':
            assert self.command == 'GET' and parse_qs(path.query) == {'secret': ['test-secret']}
            result = {'Authenticated': approve.is_set()}
        elif path.path == '/Users/AuthenticateWithQuickConnect':
            assert self.command == 'POST' and payload == {'Secret': 'test-secret'} and approve.is_set()
            result = {'User': {'Id': 'fixture-user', 'Name': 'Fixture'}, 'AccessToken': 'fake-token'}
        else:
            result = {'Items': []}
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = respond

    def log_message(self, *_):
        pass


def until(condition, message):
    for _ in range(140):
        if condition():
            return
        QTest.qWait(50)
    raise AssertionError(message)


with (
    tempfile.TemporaryDirectory(prefix='marquee-jellyfin-test-') as tmp,
    ThreadingHTTPServer(('127.0.0.1', 0), JellyfinFixture) as server,
):
    os.environ['XDG_CONFIG_HOME'] = os.environ['XDG_CACHE_HOME'] = os.environ['XDG_DATA_HOME'] = tmp
    os.environ['XDG_RUNTIME_DIR'] = tmp
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = QGuiApplication([])
    backend = Backend()
    backend.setInterfaceLanguage('nl')
    failures = []
    backend.failed.connect(lambda tag, msg: failures.append((tag, msg)))
    engine = QQmlApplicationEngine()
    engine.setUiLanguage(backend.interfaceLanguage)
    ctx = engine.rootContext()
    for key, value in {'hub': backend, 'windowed': True, 'filmOSPlayer': None}.items():
        ctx.setContextProperty(key, value)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[2] / 'app/qml/Main.qml')))
    assert engine.rootObjects()
    view = engine.rootObjects()[0]

    def open_servers():
        view.setProperty('mode', 'settings')
        view.setProperty('tab', 3)
        view.setProperty('settingsSection', 0)
        view.setProperty('zone', 'settingsRows')
        view.setProperty('pos', 0)
        view.findChild(QQuickItem, 'canvas').forceActiveFocus()
        QTest.qWait(80)

    def options():
        return view.property('settingSections').toVariant()[0]['rows']

    open_servers()
    assert [r[0] for r in options()] == [0, 1, 30, 31], options()
    QTest.keyClick(view, Qt.Key.Key_Return)
    until(lambda: view.property('mode') == 'login', 'Jellyfin menu did not open')
    address = 'http://127.0.0.1:' + str(server.server_port)
    view.findChild(QQuickItem, 'serverAddress').setProperty('text', address)
    chip = next(
        item
        for item in view.findChildren(QQuickItem)
        if item.objectName() == 'jellyfinQuickConnect' and item.metaObject().indexOfSignal('clicked()') != -1
    )
    point = chip.mapToScene(chip.boundingRect().center())
    QTest.mouseClick(
        view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(point.x()), round(point.y()))
    )
    until(
        lambda: view.property('mode') == 'pair' and view.property('codeLabel') == '654321',
        'Pairing code did not appear',
    )
    approve.set()
    until(lambda: backend.hasJellyfin and view.property('mode') == 'home', 'Jellyfin did not sign in')
    assert json.loads(backend.cfg.read_text())['uid'] == 'fixture-user'
    assert requests[:3] == [
        ('POST', '/QuickConnect/Initiate'),
        ('GET', '/QuickConnect/Connect'),
        ('POST', '/Users/AuthenticateWithQuickConnect'),
    ], requests
    open_servers()
    assert [r[0] for r in options()] == [0, 1, 30, 31], options()
    assert 'Verbonden' in options()[0][2]
    catalogue = backend.catalogs['jellyfin']
    until(catalogue.path.exists, 'Jellyfin catalogue was not cached')
    QTest.keyClick(view, Qt.Key.Key_Return)
    until(lambda: view.property('mode') == 'login', 'Linked Jellyfin menu did not open')
    sign_out = view.findChild(QQuickItem, 'jellyfinSignOut')
    assert sign_out.isVisible()
    sign_out.forceActiveFocus()
    QTest.keyClick(view, Qt.Key.Key_Return)
    until(lambda: view.findChild(QQuickItem, 'providerLogoutDialog').isVisible(), 'Sign-out confirmation did not open')
    QTest.keyClick(view, Qt.Key.Key_Right)
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert not backend.hasJellyfin
    assert not backend.cfg.exists() and not catalogue.path.exists()
    until(lambda: not backend.jellyfinLogoutPending, 'Jellyfin sign-out did not complete')
    assert ('POST', '/Sessions/Logout') in requests
    assert not failures, failures
    backend.close()
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.Type.DeferredDelete)
    server.shutdown()
    print('PASS: Jellyfin settings -> Quick Connect button -> displayed code -> successful pairing; sign-out retained')
