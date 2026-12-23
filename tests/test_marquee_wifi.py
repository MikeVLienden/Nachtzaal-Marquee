import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QTranslator, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlComponent
from PySide6.QtTest import QTest

from app.wifi import BrokerClient, Wifi, snapshot

app = QGuiApplication.instance() or QGuiApplication([])
key = '/net/connman/service/wifi_test'
row = dict(id=key, name='<b>☃</b>', security=['psk', 'sae'], strength=70, state='idle', saved=False)
reply = dict(ok=True, networks=[row], wifiAvailable=True, ethernet=dict(connected=True, address='192.0.2.1'))


class Fake:
    def __init__(self):
        self.calls = []
        self.refresh_required = False
        self.scan_refresh_required = False
        self.saved_auth_error = False

    def request(self, payload):
        self.calls.append(payload)
        if self.scan_refresh_required and payload['op'] == 'scan':
            return dict(ok=True, refreshRequired=True)
        if self.refresh_required and payload['op'] in ('connect', 'forget', 'disconnect'):
            return dict(ok=True, refreshRequired=True)
        if self.saved_auth_error:
            if payload['op'] == 'connect':
                return dict(ok=False, error='auth')
            return dict(reply, networks=[dict(row, saved=True)])
        if payload['op'] == 'connect':
            return dict(reply, networks=[dict(row, state='online', saved=True)])
        return reply


class Tests(unittest.TestCase):
    def wait(self, backend):
        for _ in range(100):
            QTest.qWait(5)
            if not backend.running:
                return
        self.fail('worker timeout')

    def test_ui(self):
        engine = QQmlEngine()
        client = Fake()
        backend = Wifi(client)
        engine.rootContext().setContextProperty('broker', backend)
        component = QQmlComponent(engine)
        base = Path(__file__).resolve().parents[1] / 'app/qml'
        component.setData(
            b"""import QtQuick
Item {
    width: 1920; height: 1080
    WifiSettings { id: page; anchors.fill: parent; backend: broker; keyboard: board }
    TVFieldKeyboard { id: board; anchors.fill: parent }
    function start() { page.start() }
    function press(k) { page.handle(k, false) }
    function typePassword() { board.insert("synthetic"); board.search() }
    function masked() { return board.visible && board.masked }
    function needsRefresh() { return page.needsRefresh }
    function selected() { return Boolean(page.selected) }
    function scanCompleted() { return page.scanCompleted }
    function stateLabel(value) { return page.connectionState({state: value}) }
}""",
            QUrl.fromLocalFile(str(base / 'Harness.qml')),
        )
        self.assertTrue(component.isReady(), component.errorString())
        ui = component.create()
        ui.start()
        self.wait(backend)

        def press(*keys):
            for k in keys:
                ui.press(int(k))
                app.processEvents()

        enter, down = Qt.Key_Return, Qt.Key_Down
        press(enter)
        self.wait(backend)
        self.assertEqual(client.calls[-1], {'op': 'scan'})
        press(down, enter, enter)
        self.assertTrue(ui.masked())
        ui.typePassword()
        press(down, enter)
        self.wait(backend)
        self.assertEqual(client.calls[-1], dict(op='connect', id=key, password='synthetic'))
        press(down, enter, enter, enter)
        self.assertEqual(len(client.calls), 3)
        press(down, enter, down, enter)
        self.wait(backend)
        self.assertEqual(client.calls[-1], dict(op='forget', id=key))
        client.refresh_required = True
        press(down, enter, enter)
        ui.typePassword()
        press(down, enter)
        self.wait(backend)
        self.assertTrue(ui.needsRefresh())
        self.assertFalse(ui.selected())
        accepted_calls = len(client.calls)
        press(down, enter)
        self.assertFalse(ui.selected())
        self.assertEqual(len(client.calls), accepted_calls)
        backend.run('connect', key, 'synthetic')
        self.assertEqual(len(client.calls), accepted_calls)
        press(Qt.Key_Up, enter)
        self.wait(backend)
        self.assertFalse(ui.needsRefresh())
        self.assertEqual(client.calls[-1], {'op': 'list'})
        client.scan_refresh_required = True
        press(enter)
        self.wait(backend)
        self.assertTrue(ui.needsRefresh())
        self.assertTrue(ui.scanCompleted())
        self.assertEqual(client.calls[-1], {'op': 'scan'})
        completed_calls = len(client.calls)
        QTest.qWait(20)
        self.assertEqual(len(client.calls), completed_calls)
        press(enter)
        self.wait(backend)
        self.assertEqual(client.calls[-1], {'op': 'list'})
        self.assertFalse(ui.needsRefresh())
        self.assertFalse(ui.scanCompleted())
        self.assertEqual(ui.stateLabel('association'), 'Verbinden\u2026')
        self.assertEqual(ui.stateLabel('disconnect'), 'Verbinding verbreken\u2026')
        translator = QTranslator()
        self.assertTrue(translator.load(str(base / 'i18n/qml_en.qm')))
        app.installTranslator(translator)
        try:
            self.assertEqual(ui.stateLabel('association'), 'Connecting\u2026')
            self.assertEqual(ui.stateLabel('disconnect'), 'Disconnecting\u2026')
        finally:
            app.removeTranslator(translator)
        client.scan_refresh_required = False
        client.refresh_required = False
        client.saved_auth_error = True
        press(enter)
        self.wait(backend)
        press(down, enter, down, enter)
        self.wait(backend)
        status = ui.findChild(QObject, 'wifiStatusLine')
        self.assertEqual(status.property('text'), 'Controleer het wachtwoord')
        press(down, down, enter)
        self.assertEqual(status.property('text'), 'Netwerk vergeten?')
        previous_count = len(client.calls)
        press(enter)  # Default Cancel must not forget the saved WiFi.
        self.assertEqual(len(client.calls), previous_count)
        press(Qt.Key_Back, Qt.Key_Back)

    def test_frames(self):
        data = json.dumps(reply, ensure_ascii=False).encode() + b'\n'
        for chunks, error in [
            ([data[:12], data[12:]], None),
            ([b'{}', b''], ValueError),
            ([b'bad\n'], ValueError),
            ([TimeoutError()], TimeoutError),
            ([b'x' * 8192] * 32, ValueError),
        ]:
            with self.subTest(error=error), patch('app.wifi.socket.socket') as factory:
                sock = factory.return_value.__enter__.return_value
                sock.recv.side_effect = chunks
                broker = BrokerClient('/synthetic')
                if error:
                    with self.assertRaises(error):
                        broker.request({'op': 'list'})
                else:
                    self.assertEqual(broker.request({'op': 'list'}), reply)
                sock.connect.assert_called_once_with('/synthetic')
                sock.sendall.assert_called_once_with(b'{"op": "list"}\n')

    def test_socket(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:
            path = folder + '/fake'
            try:
                server.bind(path)
            except PermissionError:
                self.skipTest('sandbox denies UNIX bind')
            server.listen()
            requests = []

            def serve():
                for data in (json.dumps(reply, ensure_ascii=False).encode() + b'\n', b'{}'):
                    with server.accept()[0] as conn:
                        requests.append(conn.makefile('rb').readline())
                        conn.sendall(data)

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            client = BrokerClient(path, 1)
            self.assertEqual(client.request(dict(op='list')), reply)
            with self.assertRaises(ValueError):
                client.request(dict(op='scan'))
            thread.join(1)
            self.assertEqual(json.loads(requests[0]), {'op': 'list'})
            self.assertTrue(requests[0].endswith(b'\n'))

    def test_nearby_names_do_not_hide_valid_networks(self):
        names = ['Regular', 'Unsafe\nName\x00\x7f\u202e', None, 'Another']
        networks = [dict(row, id=key + str(i), name=name) for i, name in enumerate(names)]
        result = snapshot(dict(reply, networks=networks))['networks']
        self.assertEqual([r['id'] for r in result], [key + '0', key + '1', key + '3'])
        self.assertEqual([r['name'] for r in result], ['Regular', 'Unsafe\ufffdName\ufffd\ufffd\ufffd', 'Another'])

    def test_worker_failures_release_busy(self):
        for error in (RecursionError(), RuntimeError(), TypeError()):
            with self.subTest(error=type(error)):
                client = Mock()
                client.request.side_effect = error
                backend = Wifi(client)
                results = []
                backend.updated.connect(results.append)
                backend.run('list', '', '')
                self.wait(backend)
                self.assertEqual(results, [{'error': 'failed'}])
                client.request.side_effect = None
                client.request.return_value = reply
                backend.run('list', '', '')
                self.wait(backend)
                self.assertIn('networks', results[-1])
        backend = Wifi(Fake())
        results = []
        backend.updated.connect(results.append)
        with patch('app.wifi.threading.Thread.start', side_effect=RuntimeError()):
            backend.run('list', '', '')
        self.assertFalse(backend.running)
        self.assertEqual(results, [{'error': 'failed'}])

    def test_guards(self):
        client = Fake()
        backend = Wifi(client)
        results = []
        backend.updated.connect(results.append)
        backend.run('list', '', '')
        backend.run('scan', '', '')
        backend.cancel()
        self.wait(backend)
        self.assertEqual(results, [])
        self.assertEqual(len(client.calls), 1)
        backend.run('connect', key, '')
        self.assertEqual(results, [{'error': 'invalid'}])
        for bad in (dict(id='/other'), dict(strength=101), dict(saved=1), dict(security='psk')):
            with self.assertRaises(ValueError):
                snapshot(dict(reply, networks=[dict(row, **bad)]))
        self.assertEqual(snapshot(dict(ok=False, error='private')), {'error': 'failed'})
        accepted = dict(ok=True, refreshRequired=True)
        for op in ('connect', 'disconnect', 'forget'):
            self.assertEqual(snapshot(accepted, op), {'refreshRequired': True})
        self.assertEqual(snapshot(accepted, 'scan'), {'refreshRequired': True, 'scanCompleted': True})
        with self.assertRaises(ValueError):
            snapshot(accepted, 'list')
        for mode in ('none', 'psk', 'sae', 'wep'):
            network = snapshot(dict(reply, networks=[dict(row, security=[mode])]))['networks'][0]
            self.assertEqual(network['supported'], mode != 'wep')


if __name__ == '__main__':
    unittest.main()
