"""Small async client for the image's timezone-only control broker."""

import datetime
import json
import re
import socket
import threading
import time
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt

SOCKET = '/run/nachtzaal-time/control.sock'
MAX_REPLY = 128 * 1024
ZONE_NAME = re.compile(r'[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*\Z')


def valid_zone(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and bool(ZONE_NAME.fullmatch(value))


def parse_status(value):
    if not isinstance(value, dict) or type(value.get('ok')) is not bool:
        raise ValueError('invalid broker reply')
    if not value['ok']:
        error = value.get('error')
        return {
            'ok': False,
            'error': error if isinstance(error, str) and error in ('unavailable', 'invalid', 'failed') else 'failed',
        }
    zone = value.get('timezone')
    raw = value.get('currentTime')
    zones = value.get('zones')
    sync = value.get('synchronized')
    if (
        not valid_zone(zone)
        or not isinstance(raw, str)
        or len(raw) > 80
        or not isinstance(zones, list)
        or len(zones) > 1200
        or not all(valid_zone(x) for x in zones)
        or (sync is not None and type(sync) is not bool)
    ):
        raise ValueError('invalid broker status')
    stamp = datetime.datetime.fromisoformat(raw)
    if stamp.utcoffset() is None or stamp.utcoffset().total_seconds() % 60:
        raise ValueError('missing or malformed offset')
    offset = stamp.strftime('%z')
    return {
        'ok': True,
        'timezone': zone,
        'currentTime': stamp.strftime('%Y-%m-%d %H:%M') + ' (UTC' + offset[:3] + ':' + offset[3:] + ')',
        'synchronized': sync,
        'zones': sorted(set(zones) | {zone}),
    }


class BrokerClient:
    """No clock writes locally; only the narrow, fixed Unix socket protocol."""

    def __init__(self, path=SOCKET):
        self.path = path

    def request(self, payload):
        deadline = time.monotonic() + 8
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(8)
            peer.connect(self.path)
            peer.sendall(json.dumps(payload, separators=(',', ':')).encode('utf-8') + b'\n')
            data = bytearray()
            while b'\n' not in data:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('clock broker timed out')
                peer.settimeout(remaining)
                chunk = peer.recv(min(8192, MAX_REPLY + 1 - len(data)))
                if not chunk:
                    raise ValueError('incomplete reply')
                data.extend(chunk)
                if len(data) > MAX_REPLY:
                    raise ValueError('oversized reply')
            return json.loads(data.split(b'\n', 1)[0])


class DateTime(QObject):
    changed = Signal()
    completed = Signal('QVariantMap')
    # The worker always returns plain status data; GUI properties change only
    # from the queued completion on the owner thread.
    _result = Signal(object)

    def __init__(self, client=None):
        super().__init__()
        self.client = BrokerClient() if client is None else client
        self._busy = False
        self._operation = ''
        self._pending_timezone = None
        self._status = {}
        self._error = ''
        self._result.connect(self._finish, Qt.ConnectionType.QueuedConnection)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def timezone(self):
        return self._status.get('timezone', '')

    @Property(str, notify=changed)
    def currentTime(self):
        return self._status.get('currentTime', '')

    @Property(str, notify=changed)
    def synchronization(self):
        value = self._status.get('synchronized')
        return 'synced' if value is True else 'unsynced' if value is False else 'unknown'

    @Property('QStringList', notify=changed)
    def zones(self):
        return self._status.get('zones', [])

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Slot()
    def refresh(self):
        self._request({'op': 'status'})

    @Slot(str)
    def setTimezone(self, timezone):
        if not valid_zone(timezone) or timezone not in self.zones:
            self._reject('invalid')
            return
        if self._busy:
            # A refresh can already be in flight when the picker is confirmed.
            # Preserve the first confirmed write without replacing it later.
            if self._operation == 'status' and self._pending_timezone is None:
                self._pending_timezone = timezone
            else:
                self._reject('failed')
            return
        self._request({'op': 'setTimezone', 'timezone': timezone})

    def _reject(self, error):
        self._error = error
        self.changed.emit()
        self.completed.emit({'ok': False, 'error': error})

    def _request(self, payload):
        if self._busy:
            return
        self._busy = True
        self._operation = payload['op']
        self._error = ''
        self.changed.emit()

        def run():
            try:
                result = parse_status(self.client.request(payload))
            except OSError:
                result = {'ok': False, 'error': 'unavailable'}
            except Exception:
                result = {'ok': False, 'error': 'failed'}
            # The QObject may be gone during application shutdown.
            try:
                self._result.emit(result)
            except RuntimeError:
                pass

        try:
            threading.Thread(target=run, daemon=True).start()
        except RuntimeError:
            self._finish({'ok': False, 'error': 'failed'})

    @Slot(object)
    def _finish(self, result):
        self._busy = False
        self._operation = ''
        queued = self._pending_timezone
        self._pending_timezone = None
        if result['ok']:
            self._status = result
            self._error = ''
        else:
            self._error = result['error']
        if queued is not None:
            # Recheck against the latest catalogue, or the last good one if
            # this refresh failed. Keep the UI busy until the write completes.
            if queued not in self.zones:
                self._reject('invalid')
            else:
                self._request({'op': 'setTimezone', 'timezone': queued})
            return
        self.changed.emit()
        self.completed.emit(result)
