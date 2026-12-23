"""Offline-only protocol and native UI tests for network configuration."""

import json
import os
from pathlib import Path
import socket
import tempfile
import threading
from unittest.mock import patch

from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete

from app.network_config import NetworkConfiguration, configuration, snapshot
from app.wifi import BrokerClient

ETH = '/net/connman/service/ethernet_test_cable'
WIFI = '/net/connman/service/wifi_test_psk'
V4 = {'method': 'dhcp', 'address': '192.0.2.10', 'prefix': 24, 'gateway': '192.0.2.1'}
V6 = {'method': 'auto', 'address': '2001:db8::1', 'prefix': 64, 'gateway': ''}
REPLY = {
    'ok': True,
    'interfaces': [
        {'id': ETH, 'type': 'ethernet', 'name': 'eth0', 'state': 'online', 'ipv4': V4, 'ipv6': V6, 'dns': []},
        {'id': WIFI, 'type': 'wifi', 'name': 'Test WLAN', 'state': 'ready', 'ipv4': V4, 'ipv6': V6, 'dns': []},
    ],
}


def manual():
    return {
        'ipv4': dict(V4, method='manual'),
        'ipv6': dict(V6, method='manual'),
        'dns': '192.0.2.53, 2001:db8::53',
    }


class Fake:
    def __init__(self):
        self.calls = []
        self.failure = None
        self.list_failure = None
        self.reply = REPLY

    def request(self, payload):
        self.calls.append(payload)
        if payload['op'] == 'configure' and self.failure:
            return {'ok': False, 'error': self.failure}
        if payload['op'] == 'interfaces' and self.list_failure:
            return {'ok': False, 'error': self.list_failure}
        return self.reply


def test_protocol():
    values = configuration(manual())
    assert values['dns'] == ['192.0.2.53', '2001:db8::53']
    assert configuration({'ipv4': V4, 'ipv6': V6, 'dns': ''}) == {
        'ipv4': {'method': 'dhcp'},
        'ipv6': {'method': 'auto'},
        'dns': [],
    }
    for field, value in (
        ('address', '999.99.99.99'),
        ('gateway', '2001:db8::1'),
        ('gateway', '192.0.2.10'),
        ('gateway', '198.51.100.1'),
        ('prefix', 33),
        ('prefix', 0),
        ('prefix', True),
    ):
        invalid = manual()
        invalid['ipv4'][field] = value
        try:
            configuration(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid IP input accepted')
    for gateway in ('2001:db8::1', '2001:db9::1'):
        invalid = manual()
        invalid['ipv6']['gateway'] = gateway
        try:
            configuration(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError('unsafe IPv6 gateway accepted')
    link_local = manual()
    link_local['ipv6']['gateway'] = 'fe80::1'
    assert configuration(link_local)['ipv6']['gateway'] == 'fe80::1'
    for invalid_dns in ('192.0.2.1,', 'host.example', '::', '192.0.2.1,2.2.2.2,3.3.3.3,4.4.4.4,5.5.5.5'):
        try:
            configuration(dict(manual(), dns=invalid_dns))
        except ValueError:
            pass
        else:
            raise AssertionError('invalid DNS accepted')
    assert snapshot({'ok': False, 'error': 'rollback'}, 'configure')['refreshRequired']
    assert snapshot({'ok': False, 'error': 'failed'}, 'interfaces')['refreshRequired']
    assert not snapshot({'ok': False, 'error': 'invalid'}, 'configure')['refreshRequired']
    assert snapshot({'ok': True, 'refreshRequired': True}, 'configure')['refreshRequired']
    invalid = dict(REPLY['interfaces'][0], id='/tmp/eth')
    assert len(snapshot(dict(REPLY, interfaces=[invalid, *REPLY['interfaces']]), 'interfaces')['interfaces']) == 2
    external_dns = ['192.0.2.%d' % i for i in range(1, 7)]
    many = dict(REPLY['interfaces'][0], dns=external_dns)
    assert snapshot(dict(REPLY, interfaces=[many]), 'interfaces')['interfaces'][0]['dns'] == external_dns
    readonly = dict(REPLY['interfaces'][0], configurable=False, ipv4=dict(V4, method='auto'))
    row = snapshot(dict(REPLY, interfaces=[readonly]), 'interfaces')['interfaces'][0]
    assert not row['configurable'] and row['ipv4']['method'] == 'auto'
    unknown = dict(REPLY['interfaces'][0], ipv4={'method': 'unsupported'})
    assert not snapshot(dict(REPLY, interfaces=[unknown]), 'interfaces')['interfaces'][0]['configurable']
    off = {'method': 'off', 'prefix': None}
    assert configuration({'ipv4': off, 'ipv6': V6, 'dns': []})['ipv4'] == {'method': 'off'}

    with tempfile.TemporaryDirectory() as work, socket.socket(socket.AF_UNIX) as listener:
        path = str(Path(work) / 'fake.sock')
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(3)
        requests = []

        def exchange():
            for _ in range(2):
                with listener.accept()[0] as peer:
                    peer.settimeout(3)
                    requests.append(json.loads(peer.makefile('rb').readline()))
                    peer.sendall(json.dumps(REPLY).encode() + b'\n')

        worker = threading.Thread(target=exchange)
        worker.start()
        broker = BrokerClient(path, timeout=3)
        request = {'op': 'configure', 'id': ETH, **values}
        assert len(snapshot(broker.request({'op': 'interfaces'}), 'interfaces')['interfaces']) == 2
        assert 'interfaces' in snapshot(broker.request(request), 'configure')
        worker.join(timeout=4)
        assert not worker.is_alive()
        assert requests == [{'op': 'interfaces'}, request]


def test_ui():
    with (
        tempfile.TemporaryDirectory() as work,
        patch.dict(os.environ, {f'XDG_{name}_HOME': work for name in ('CONFIG', 'CACHE', 'DATA', 'STATE')}),
    ):
        from app.main import Backend

        app = QGuiApplication([])
        fake = Fake()
        network = NetworkConfiguration(fake)
        backend = Backend(allow_display=False)
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None, networkConfigBackend=network).items():
            engine.rootContext().setContextProperty(name, value)
        engine.setUiLanguage('en')
        warnings = []
        engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), warnings
        window = engine.rootObjects()[0]
        window.resize(3840, 2160)
        page = window.findChild(QQuickItem, 'networkConfiguration')
        keyboard = window.findChild(QQuickItem, 'tvFieldKeyboard')
        status = page.findChild(QQuickItem, 'networkConfigStatus')
        listing = page.findChild(QQuickItem, 'networkConfigList')

        def wait(predicate):
            for _ in range(100):
                if predicate():
                    return
                QTest.qWait(20)
            raise AssertionError((status.property('text'), warnings))

        def key(code):
            QTest.keyClick(window, code)
            QTest.qWait(40)

        def select(item):
            options = page.property('options').toVariant()
            want = options.index(item)
            for _ in options:
                current = listing.property('currentIndex')
                if current == want:
                    break
                key(Qt.Key_Down if current < want else Qt.Key_Up)
            assert listing.property('currentIndex') == want
            key(Qt.Key_Return)

        def section(lang):
            backend.setInterfaceLanguage(lang)
            engine.setUiLanguage(lang)
            window.activateTab(3)
            window.enterContent()
            QTest.qWait(60)
            sections = window.property('settingSections').toVariant()
            pos = next(i for i, item in enumerate(sections) if item.get('key') == 'wifi')
            for _ in sections:
                key(Qt.Key_Up)
            for _ in range(pos):
                key(Qt.Key_Down)
            assert window.property('settingsSection') == pos
            # The fixture has only the configuration broker; WiFi must not
            # expose a dead control when its backend is absent.
            assert len(sections[pos]['rows']) == 1
            assert sections[pos]['rows'][0][1] == ('Network Configuration' if lang == 'en' else 'Netwerkconfiguratie')
            key(Qt.Key_Right)
            key(Qt.Key_Return)
            wait(lambda: page.isVisible() and not page.property('busy'))

        def select_interface(i):
            key(Qt.Key_Down)
            if i:
                key(Qt.Key_Down)
            key(Qt.Key_Return)
            assert page.property('selected')['id'] == (WIFI if i else ETH)

        def edit(field, text):
            select(field)
            assert keyboard.isVisible()
            # Type through the existing keyboard, starting with an empty draft.
            keyboard.setProperty('draft', '')
            for char in text:
                QTest.keyClick(window, char)
            key(Qt.Key_Return)
            assert not keyboard.isVisible()

        def find_item(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = find_item(child, name)
                if found is not None:
                    return found
            return None

        def click_action(name):
            item = find_item(window.contentItem(), 'networkConfig-' + name)
            assert item is not None
            pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(40)

        try:
            section('en')
            select_interface(0)
            select('ipv4')
            select('ipv6')
            edit('address4', '192.0.2.11')
            edit('prefix4', '25')
            edit('gateway4', '192.0.2.2')
            edit('address6', '2001:db8::11')
            edit('prefix6', '56')
            edit('gateway6', '2001:db8::2')
            select('dnsMode')
            edit('dns', 'invalid')
            select('apply')
            assert 'Invalid input' in status.property('text') and not page.property('confirming')
            assert fake.calls == [{'op': 'interfaces'}]
            edit('dns', '192.0.2.53,2001:db8::53')
            select('apply')
            assert 'network connection may be lost' in status.property('text')
            key(Qt.Key_Return)  # Default Cancel.
            assert len(fake.calls) == 1
            select('apply')
            select('confirm')
            wait(lambda: not page.property('busy'))
            expected = manual()
            expected['ipv4'].update(address='192.0.2.11', prefix=25, gateway='192.0.2.2')
            expected['ipv6'].update(address='2001:db8::11', prefix=56, gateway='2001:db8::2')
            assert fake.calls[-1] == {'op': 'configure', 'id': ETH, **configuration(expected)}
            assert 'saved' in status.property('text')
            key(Qt.Key_Escape)
            section('nl')
            select_interface(1)
            select('ipv6')
            select('ipv6')
            click_action('apply')
            assert page.property('confirming')
            fake.failure = 'rollback'
            click_action('confirm')
            wait(lambda: not page.property('busy'))
            assert 'deels uitgevoerd' in status.property('text')
            assert page.property('needsRefresh')
            assert 'apply' not in page.property('options').toVariant()
            assert fake.calls[-1]['id'] == WIFI and fake.calls[-1]['ipv6'] == {'method': 'off'}
            click_action('refresh')
            wait(lambda: not page.property('busy'))
            assert not page.property('needsRefresh')
            key(Qt.Key_Escape)
            assert not page.isVisible()

            fake.failure = None
            # Existing external DNS configuration over the editor's limit is
            # shown as a read-only service. Never silently truncate it.
            many = dict(REPLY['interfaces'][0], configurable=False, dns=['192.0.2.%d' % i for i in range(1, 7)])
            off = dict(REPLY['interfaces'][1], ipv4={'method': 'off', 'address': '', 'prefix': 0, 'gateway': ''})
            fake.reply = dict(REPLY, interfaces=[many, off])
            section('en')
            select_interface(0)
            assert 'More than four DNS servers' in status.property('text')
            assert page.property('options').toVariant() == ['refresh', 'back']
            assert not network.validate(ETH, manual())
            key(Qt.Key_Escape)
            # If refresh fails, even previously valid service IDs are stale.
            fake.list_failure = 'failed'
            select('refresh')
            wait(lambda: not page.property('busy'))
            assert page.property('needsRefresh')
            assert page.property('options').toVariant() == ['refresh', 'back']
            assert not network.validate(WIFI, manual())
            assert 'Could not retrieve network configuration' in status.property('text')
            fake.list_failure = None
            select('refresh')
            wait(lambda: not page.property('busy'))
            select_interface(1)
            assert page.property('method4') == 'off'
            select('ipv4')
            assert page.property('method4') == 'dhcp'
            select('ipv4')  # DHCP -> manual: missing prefix must remain blank.
            select('prefix4')
            assert keyboard.isVisible() and keyboard.property('draft') == ''
            key(Qt.Key_Escape)
            select('apply')
            assert 'Invalid input' in status.property('text')
            select('ipv4')  # manual -> off
            select('ipv4')  # off -> DHCP
            select('apply')
            select('confirm')
            wait(lambda: not page.property('busy'))
            assert fake.calls[-1]['ipv4'] == {'method': 'dhcp'}
            fake.reply = dict(
                REPLY, interfaces=[dict(REPLY['interfaces'][0], configurable=False, ipv4=dict(V4, method='auto'))]
            )
            select('refresh')
            wait(lambda: not page.property('busy'))
            select_interface(0)
            assert 'cannot be edited' in status.property('text')
            assert page.property('options').toVariant() == ['refresh', 'back']
            assert not network.validate(ETH, manual())
        finally:
            window.close()
            delete(engine)
            backend.close()
            app.processEvents()


if __name__ == '__main__':
    test_protocol()
    test_ui()
    print(
        'PASS: offline socket validation, bilingual keyboard and mouse configuration, opt-in apply, rollback recovery'
    )
