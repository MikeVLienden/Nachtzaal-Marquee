"""Offline-only tests for LAN discovery; no UDP/TCP requests are broadcast."""

import ipaddress
import socket
import struct
import threading
import time
import unittest
from unittest.mock import patch, mock_open, MagicMock, call

from app import smb_discovery as discovery


def hex_address(value):
    return f'{struct.unpack("<I", ipaddress.IPv4Address(value).packed)[0]:08X}'


def routes(*records):
    body = ['Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT']
    for device, net, gateway, flags, metric in records:
        network = ipaddress.IPv4Network(net)
        body.append(
            ' '.join(
                (
                    device,
                    hex_address(network.network_address),
                    hex_address(gateway),
                    f'{flags:04X}',
                    '0',
                    '0',
                    str(metric),
                    hex_address(network.netmask),
                    '0',
                    '0',
                    '0',
                )
            )
        )
    return '\n'.join(body)


class DiscoveryTests(unittest.TestCase):
    def test_only_direct_private_active_interface_slice(self):
        data = routes(
            ('eth0', '0.0.0.0/0', '10.1.0.1', 3, 5),
            ('eth0', '10.0.0.0/8', '0.0.0.0', 1, 10),
            ('tun0', '10.2.0.0/24', '0.0.0.0', 1, 1),
            ('docker0', '172.20.0.0/24', '0.0.0.0', 1, 1),
            ('eno2', '8.8.8.0/24', '0.0.0.0', 1, 1),
            ('eth2', '192.168.10.0/24', '0.0.0.0', 0, 1),
            ('wlan0', '192.168.11.0/24', '0.0.0.0', 1, 1),
        )
        addresses = {'eth0': '10.1.2.3', 'eno2': '8.8.8.1'}
        found = discovery._targets(
            data, lambda name: ipaddress.IPv4Address(addresses[name]) if name in addresses else None, lambda _: True
        )
        self.assertEqual(len(found), 253)
        self.assertTrue(all(a.startswith('10.1.2.') and s == '10.1.2.3' and d == 'eth0' for a, s, d in found))
        self.assertNotIn(('10.1.2.3', '10.1.2.3', 'eth0'), found)

    def test_conflicting_more_specific_route_excluded(self):
        data = routes(
            ('wlan0', '192.168.2.0/24', '0.0.0.0', 1, 10),
            ('tun0', '192.168.2.128/25', '0.0.0.0', 1, 5),
            ('wlan0', '192.168.2.8/30', '192.168.2.1', 3, 5),
        )
        found = discovery._targets(data, lambda _: ipaddress.IPv4Address('192.168.2.4'), lambda _: True)
        ips = {ipaddress.IPv4Address(a) for a, _, _ in found}
        self.assertNotIn(ipaddress.IPv4Address('192.168.2.8'), ips)
        self.assertNotIn(ipaddress.IPv4Address('192.168.2.129'), ips)
        self.assertIn(ipaddress.IPv4Address('192.168.2.12'), ips)

    def test_total_cap_and_small_subnets(self):
        data = routes(
            ('eth0', '192.168.1.0/30', '0.0.0.0', 1, 1),
            ('eth1', '192.168.2.0/24', '0.0.0.0', 1, 2),
            ('eth2', '192.168.3.0/24', '0.0.0.0', 1, 3),
        )
        found = discovery._targets(
            data,
            lambda name: ipaddress.IPv4Address(
                {'eth0': '192.168.1.1', 'eth1': '192.168.2.1', 'eth2': '192.168.3.1'}[name]
            ),
            lambda _: True,
        )
        self.assertEqual(found[0], ('192.168.1.2', '192.168.1.1', 'eth0'))
        self.assertEqual(len(found), 254)

    def test_scan_contract_concurrency_and_cancellation(self):
        data = routes(('eth0', '192.168.2.0/24', '0.0.0.0', 1, 10))
        lock = threading.Lock()
        seen = []
        active = high = 0

        def probe(ip, source, device, timeout):
            nonlocal active, high
            with lock:
                active += 1
                high = max(high, active)
                seen.append(ip)
            time.sleep(0.002)
            with lock:
                active -= 1
            return ip in ('192.168.2.10', '192.168.2.2')

        with (
            patch('builtins.open', mock_open(read_data=data)),
            patch.object(discovery, '_interface_ipv4', return_value=ipaddress.IPv4Address('192.168.2.1')),
            patch.object(discovery, '_probe', side_effect=probe),
            patch.object(discovery, '_physical_device', return_value=True),
        ):
            self.assertEqual(
                discovery.discover_smb_servers(),
                [
                    {'address': '192.168.2.2', 'name': '192.168.2.2'},
                    {'address': '192.168.2.10', 'name': '192.168.2.10'},
                ],
            )
            self.assertEqual(len(seen), 253)
            self.assertLessEqual(high, 24)
            seen.clear()
            self.assertEqual(discovery.discover_smb_servers(lambda: True), [])
            self.assertEqual(seen, [])

    def test_probe_binds_interface_and_never_sends_payload(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.connect_ex.return_value = 0
        with patch.object(socket, 'socket', return_value=sock):
            self.assertTrue(discovery._probe('192.168.2.2', '192.168.2.1', 'wlan0', 0.1))
        self.assertEqual(
            sock.setsockopt.call_args_list,
            [
                call(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b'wlan0\0'),
                call(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1),
            ],
        )
        self.assertLess(
            sock.method_calls.index(call.setsockopt(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1)),
            sock.method_calls.index(call.connect_ex(('192.168.2.2', 445))),
        )
        sock.bind.assert_called_once_with(('192.168.2.1', 0))
        sock.connect_ex.assert_called_once_with(('192.168.2.2', 445))
        sock.send.assert_not_called()
        sock.sendall.assert_not_called()
        sock.setsockopt.side_effect = PermissionError()
        sock.connect_ex.reset_mock()
        with patch.object(socket, 'socket', return_value=sock):
            self.assertFalse(discovery._probe('192.168.2.2', '192.168.2.1', 'wlan0', 0.1))
        sock.connect_ex.assert_not_called()
        sock.setsockopt.side_effect = [None, PermissionError()]
        with patch.object(socket, 'socket', return_value=sock):
            self.assertFalse(discovery._probe('192.168.2.2', '192.168.2.1', 'wlan0', 0.1))
        sock.connect_ex.assert_not_called()

    def test_malformed_non_ascii_route_does_not_hide_valid_routes(self):
        data = routes(('eth0', '192.168.2.0/30', '0.0.0.0', 1, 10))
        data += '\neth\udcff 00000000 00000000 0001 0 0 0 00000000'
        result = discovery._targets(data, lambda _: ipaddress.IPv4Address('192.168.2.1'), lambda _: True)
        self.assertEqual(result, [('192.168.2.2', '192.168.2.1', 'eth0')])

    def test_device_filter_and_cancel_during_target_selection(self):
        data = routes(('eth0', '192.168.2.0/24', '0.0.0.0', 1, 10))
        self.assertEqual(discovery._targets(data, lambda _: ipaddress.IPv4Address('192.168.2.1'), lambda _: False), [])
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls >= 30

        self.assertEqual(
            discovery._targets(data, lambda _: ipaddress.IPv4Address('192.168.2.1'), lambda _: True, cancelled), []
        )
        self.assertEqual(calls, 30)
        self.assertEqual(
            discovery._targets(
                data, lambda _: ipaddress.IPv4Address('192.168.2.1'), lambda _: True, deadline=time.monotonic() - 1
            ),
            [],
        )

    def test_cancel_during_scan(self):
        data = routes(('eth0', '192.168.2.0/24', '0.0.0.0', 1, 10))
        stop = threading.Event()
        seen = []

        def probe(ip, source, device, timeout):
            seen.append(ip)
            stop.set()
            return True

        with (
            patch('builtins.open', mock_open(read_data=data)),
            patch.object(discovery, '_interface_ipv4', return_value=ipaddress.IPv4Address('192.168.2.1')),
            patch.object(discovery, '_probe', side_effect=probe),
            patch.object(discovery, '_physical_device', return_value=True),
        ):
            self.assertEqual(discovery.discover_smb_servers(stop.is_set), [])
        self.assertGreaterEqual(len(seen), 1)
        self.assertLessEqual(len(seen), discovery.MAX_WORKERS)


if __name__ == '__main__':
    unittest.main()
