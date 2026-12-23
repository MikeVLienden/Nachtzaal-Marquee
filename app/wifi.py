"""Marquee's in-memory network broker client."""

import json
import re
import socket
import threading
import time
import unicodedata

from PySide6.QtCore import QObject, Signal, Slot, Qt


class BrokerClient:
    def __init__(self, path='/run/nachtzaal-network/control.sock', timeout=None):
        self.path = path
        self.timeout = timeout

    def request(self, payload):
        data = json.dumps(payload, ensure_ascii=False).encode() + b'\n'
        if len(data) > 4096:
            raise ValueError
        # Broker connect/forget/disconnect may include a fresh service list.
        timeout = self.timeout if self.timeout is not None else (22 if payload.get('op') in ('list', 'scan') else 55)
        deadline = time.monotonic() + timeout
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(self.path)
            sock.sendall(data)
            buf = bytearray()
            while len(buf) < 262144:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                sock.settimeout(remaining)
                chunk = sock.recv(min(8192, 262144 - len(buf)))
                if not chunk:
                    break
                buf.extend(chunk)
                if b'\n' in chunk:
                    if buf.count(b'\n') != 1 or not buf.endswith(b'\n'):
                        break
                    return json.loads(buf.decode('utf8'))
        raise ValueError


def string(value, limit=256):
    if not isinstance(value, str) or len(value.encode()) > limit or any(ord(c) < 32 for c in value):
        raise ValueError
    return value


def display_ssid(value):
    # Names are user-controlled radio data, never IDs. Keep the network
    # selectable, but display line breaks, controls and bidi overrides safely.
    if not isinstance(value, str) or len(value.encode('utf-8', 'replace')) > 256:
        raise ValueError
    return ''.join(
        '\ufffd'
        if unicodedata.category(char) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') and char not in ('\u200c', '\u200d')
        else char
        for char in value
    )


def snapshot(reply, operation='list'):
    if reply['ok'] is False:
        code = reply['error']
        return {
            'error': code
            if code in ('unavailable', 'timeout', 'auth', 'unsupported', 'failed', 'busy', 'invalid')
            else 'failed'
        }
    if reply['ok'] is True and reply.get('refreshRequired') is True:
        if operation not in ('scan', 'connect', 'disconnect', 'forget'):
            raise ValueError
        return {'refreshRequired': True, 'scanCompleted': True} if operation == 'scan' else {'refreshRequired': True}
    rows = reply['networks']
    available = reply['wifiAvailable']
    if reply['ok'] is not True or type(available) != bool or not isinstance(rows, list):
        raise ValueError
    result = dict(networks=[], wifiAvailable=available)
    seen = set()
    for row in rows:
        key = string(row['id'], 1024)
        strength, security = row['strength'], row['security']
        if (
            not re.fullmatch(r'/net/connman/service/wifi_[A-Za-z0-9_]+', key)
            or key in seen
            or type(strength) != int
            or not 0 <= strength <= 100
            or type(row['saved']) != bool
            or not isinstance(security, list)
        ):
            raise ValueError
        seen.add(key)
        modes = [string(mode, 32).lower() for mode in security]
        opened = modes in (['none'], ['open'])
        supported = opened or (
            bool(set(modes) & {'psk', 'sae', 'wpa', 'wpa2', 'wpa3', 'wpa-psk', 'wpa2-psk', 'wpa3-sae'})
            and not set(modes) & {'wep', 'ieee8021x', 'eap', 'enterprise'}
        )
        state = string(row['state'], 32)
        try:
            name = display_ssid(row.get('name'))
        except ValueError:
            continue  # One malformed display name must not hide valid networks.
        result['networks'].append(
            dict(
                id=key,
                name=name,
                strength=strength,
                security=modes,
                saved=row['saved'],
                state=state,
                connected=state in ('ready', 'online'),
                supported=supported,
                opened=opened,
            )
        )
    if 'ethernet' in reply:
        eth = reply['ethernet']
        if type(eth['connected']) != bool:
            raise ValueError
        result['ethernet'] = dict(connected=eth['connected'], address=string(eth.get('address') or ''))
    return result


class Wifi(QObject):
    updated = Signal('QVariantMap')
    _done = Signal(int, object)

    def __init__(self, client=None):
        super().__init__()
        self.client = BrokerClient() if client is None else client
        self._done.connect(self._finish, Qt.QueuedConnection)
        self.generation = 0
        self.running = False
        self.cancel()

    @Slot()
    def cancel(self):
        # Invalidate local delivery only: an already sent, authorized broker action may complete.
        self.generation += 1
        self.rows = {}
        self.reload = False

    @Slot(str, str, str)
    def run(self, op, key, password):
        if self.running:
            if op == 'list' and self.running != self.generation:
                self.reload = True
            return
        payload = {'op': op}
        row = self.rows.get(key)
        valid = not password or op == 'connect'
        if op in ('list', 'scan'):
            valid &= not key
        elif row and op in ('connect', 'forget', 'disconnect'):
            payload['id'] = key
            if op == 'forget':
                valid &= row['saved']
            elif op == 'disconnect':
                valid &= row['connected']
            else:
                valid &= row['supported'] and not row['connected']
                if password:
                    try:
                        valid &= not row['opened'] and 0 < len(password.encode()) <= 64
                    except UnicodeError:
                        valid = False
                    valid &= not any(ord(c) < 32 for c in password)
                    payload['password'] = password
                else:
                    valid &= row['opened'] or row['saved']
        else:
            valid = False
        if not valid:
            self.updated.emit({'error': 'invalid'})
            return
        self.running = self.generation
        try:
            threading.Thread(target=self._worker, args=(self.running, payload), daemon=True).start()
        except RuntimeError:
            self.running = False
            self.updated.emit({'error': 'failed'})

    def _worker(self, generation, payload):
        try:
            result = snapshot(self.client.request(payload), payload['op'])
        except TimeoutError:
            result = {'error': 'timeout'}
        except OSError:
            result = {'error': 'unavailable'}
        except Exception:
            result = {'error': 'failed'}
        try:
            self._done.emit(generation, result)
        except RuntimeError:
            pass  # Window already destroyed.

    def _finish(self, generation, result):
        self.running = False
        if generation != self.generation:
            if self.reload:
                self.reload = False
                self.run('list', '', '')
            return
        if result.get('refreshRequired'):
            # Keep stale presentation rows in QML only. No further mutations
            # may use those handles before a fresh broker snapshot is received.
            self.rows = {}
        if 'networks' in result:
            self.rows = {r['id']: r for r in result['networks'] if result['wifiAvailable']}
        self.updated.emit(result)
