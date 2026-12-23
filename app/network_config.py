"""Network configuration client; privileged changes only via ConnMan broker."""

import ipaddress
import re
import threading

from PySide6.QtCore import QObject, Signal, Slot, Qt

from . import wifi

SERVICE = re.compile(r'/net/connman/service/(ethernet|wifi)_[A-Za-z0-9_]+\Z')
ERRORS = {'invalid', 'failed', 'rollback', 'timeout', 'unavailable', 'unsupported', 'busy', 'notfound', 'partial'}


def ip(value, version=None, allow_empty=False):
    if not isinstance(value, str) or len(value) > 64 or '%' in value:
        raise ValueError
    value = value.strip()
    if allow_empty and not value:
        return ''
    address = ipaddress.ip_address(value)
    if version is not None and address.version != version:
        raise ValueError
    if address.is_unspecified or address.is_multicast:
        raise ValueError
    return str(address)


def settings(values, version, snapshot=False):
    if not isinstance(values, dict):
        raise ValueError
    method = values.get('method')
    methods = ('dhcp', 'manual', 'off') if version == 4 else ('auto', 'manual', 'off')
    if snapshot:
        methods += ('unsupported', 'auto') if version == 4 else ('unsupported',)
    if method not in methods:
        raise ValueError
    if method != 'manual' and not snapshot:
        return {'method': method}
    address = ip(values.get('address', ''), version, allow_empty=snapshot and method != 'manual')
    gateway = ip(values.get('gateway', ''), version, allow_empty=True)
    prefix = values.get('prefix')
    if snapshot and method != 'manual' and prefix is None:
        prefix = 0
    if isinstance(prefix, str) and re.fullmatch(r'[0-9]{1,3}', prefix):
        prefix = int(prefix)
    if type(prefix) is not int or not (0 if snapshot else 1) <= prefix <= (32 if version == 4 else 128):
        raise ValueError
    if not snapshot and gateway:
        host = ipaddress.ip_address(address)
        router = ipaddress.ip_address(gateway)
        if router == host or (
            not (version == 6 and router.is_link_local)
            and router not in ipaddress.ip_network(f'{address}/{prefix}', strict=False)
        ):
            raise ValueError
    return {'method': method, 'address': address, 'prefix': prefix, 'gateway': gateway}


def configuration(values, snapshot=False):
    if not isinstance(values, dict):
        raise ValueError
    addresses = values.get('dns')
    if isinstance(addresses, str) and not snapshot:
        addresses = addresses.split(',') if addresses.strip() else []
    if not isinstance(addresses, list) or len(addresses) > (64 if snapshot else 4):
        raise ValueError
    return {
        'ipv4': settings(values.get('ipv4'), 4, snapshot),
        'ipv6': settings(values.get('ipv6'), 6, snapshot),
        'dns': [ip(address) for address in addresses]
        if snapshot
        else list(dict.fromkeys(ip(address) for address in addresses)),
    }


def snapshot(reply, op):
    if not isinstance(reply, dict) or type(reply.get('ok')) is not bool:
        raise ValueError
    if not reply['ok']:
        error = reply.get('error')
        code = error if isinstance(error, str) and error in ERRORS else 'failed'
        return {'error': code, 'refreshRequired': op == 'interfaces' or code not in ('invalid', 'unsupported', 'busy')}
    if reply.get('refreshRequired') is True and op == 'configure':
        return {'refreshRequired': True}
    rows = reply.get('interfaces')
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError
    interfaces = []
    seen = set()
    for row in rows:
        try:
            if not isinstance(row, dict):
                raise ValueError
            key = wifi.string(row.get('id'), 1024)
            match = SERVICE.fullmatch(key)
            kind = row.get('type')
            if not match or match[1] != kind or key in seen:
                raise ValueError
            name = wifi.display_ssid(row.get('name'))
            state = wifi.string(row.get('state'), 32)
            values = configuration(row, snapshot=True)
            configurable = row.get('configurable', True)
            if type(configurable) is not bool:
                raise ValueError
            # Never translate an unsupported native method into a writable mode.
            configurable &= values['ipv4']['method'] in ('dhcp', 'manual', 'off')
            configurable &= values['ipv6']['method'] in ('auto', 'manual', 'off')
        except (ValueError, TypeError, UnicodeError):
            continue
        seen.add(key)
        interfaces.append(
            {'id': key, 'name': name, 'type': kind, 'state': state, 'configurable': configurable, **values}
        )
    return {'interfaces': interfaces}


class NetworkConfiguration(QObject):
    updated = Signal('QVariantMap')
    _done = Signal(int, object)

    def __init__(self, client=None):
        super().__init__()
        self.client = wifi.BrokerClient() if client is None else client
        self._done.connect(self._finish, Qt.QueuedConnection)
        self.generation = 0
        self.running = False
        self.rows = {}
        self.reload = False

    @Slot()
    def cancel(self):
        self.generation += 1
        self.rows = {}
        self.reload = False

    @Slot(str, 'QVariantMap', result=bool)
    def validate(self, key, values):
        try:
            if key not in self.rows or not self.rows[key]['configurable'] or len(self.rows[key]['dns']) > 4:
                return False
            configuration(values)
            return True
        except (ValueError, TypeError):
            return False

    @Slot(str, str, 'QVariantMap')
    def run(self, op, key, values):
        if self.running is not False:
            if op == 'interfaces' and self.running != self.generation:
                self.reload = True
            return
        payload = {'op': op}
        if op == 'configure':
            if not self.validate(key, values):
                self.updated.emit({'error': 'invalid'})
                return
            payload.update(id=key, **configuration(values))
        elif op != 'interfaces' or key or values:
            self.updated.emit({'error': 'invalid'})
            return
        if op == 'interfaces':
            self.rows = {}
        self.running = self.generation
        try:
            threading.Thread(target=self._worker, args=(self.generation, payload), daemon=True).start()
        except RuntimeError:
            self.running = False
            self.updated.emit({'error': 'failed', 'refreshRequired': op == 'interfaces'})

    def _worker(self, generation, payload):
        uncertain = payload['op'] in ('configure', 'interfaces')
        try:
            result = snapshot(self.client.request(payload), payload['op'])
        except TimeoutError:
            result = {'error': 'timeout', 'refreshRequired': uncertain}
        except OSError:
            result = {'error': 'unavailable', 'refreshRequired': uncertain}
        except Exception:
            result = {'error': 'failed', 'refreshRequired': uncertain}
        try:
            self._done.emit(generation, result)
        except RuntimeError:
            pass

    def _finish(self, generation, result):
        self.running = False
        if generation != self.generation:
            if self.reload:
                self.reload = False
                self.run('interfaces', '', {})
            return
        if result.get('refreshRequired'):
            self.rows = {}
        if 'interfaces' in result:
            self.rows = {row['id']: row for row in result['interfaces']}
        self.updated.emit(result)
