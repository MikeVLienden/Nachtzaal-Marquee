"""Explicit, read-only discovery of possible SMB servers on a directly attached LAN.

An open TCP port is a candidate, not proof of an SMB server. Discovery does not
send SMB requests, credentials, banners, or DNS lookups; enumeration is separate.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeout
import errno
import ipaddress
from pathlib import Path
import re
import socket
import struct
import time

MAX_TARGETS = 254
MAX_WORKERS = 24
PROBE_TIMEOUT = 0.45
SCAN_TIMEOUT = 10.0
_PRIVATE = tuple(ipaddress.IPv4Network(cidr) for cidr in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
# Kernel naming conventions for Ethernet and wireless LAN interfaces. Do not
# scan VPN/tunnel or container bridges, even if they have private routes.
_LAN_DEVICE = re.compile(r'(?:eth|en|wlan|wl)[A-Za-z0-9_.-]*', re.ASCII)


def _private(address):
    return any(address in net for net in _PRIVATE)


def _route_address(text):
    if len(text) != 8:
        raise ValueError('Invalid IPv4 route')
    return ipaddress.IPv4Address(struct.pack('<I', int(text, 16)))


def _expired(cancelled, deadline):
    return cancelled() or time.monotonic() >= deadline


def _routes(text, cancelled, deadline):
    for line in text.splitlines()[1:]:
        if _expired(cancelled, deadline):
            return
        fields = line.split()
        if len(fields) < 8:
            continue
        name, dest, gateway, flags, _, _, metric, mask = fields[:8]
        if len(name) > 15 or not name.isascii():
            continue
        try:
            flags = int(flags, 16)
            if not flags & 1:
                continue
            direct = not flags & (2 | 4 | 0x200) and int(gateway, 16) == 0
            net = ipaddress.IPv4Network((_route_address(dest), str(_route_address(mask))), strict=True)
            yield name, net, int(metric), direct
        except (ValueError, OverflowError, struct.error):
            continue


def _interface_ipv4(name):
    # Linux SIOCGIFFLAGS and SIOCGIFADDR; no dependence on ip/ifconfig packages.
    import fcntl

    request = struct.pack('256s', name.encode('ascii'))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        flags = struct.unpack_from('H', fcntl.ioctl(sock, 0x8913, request), 16)[0]
        if not flags & 1 or not flags & 0x40 or flags & (0x8 | 0x10):
            return None  # not UP/RUNNING, or loopback/point-to-point
        reply = fcntl.ioctl(sock, 0x8915, request)
    return ipaddress.IPv4Address(reply[20:24])


def _physical_device(name):
    return (Path('/sys/class/net') / name / 'device').exists()


def _targets(
    route_text, interface_ipv4, physical_device=_physical_device, cancelled=lambda: False, deadline=float('inf')
):
    candidates = []
    source_by_device = {}
    seen = set()
    routes = list(_routes(route_text, cancelled, deadline))
    if _expired(cancelled, deadline):
        return []
    for name, net, metric, direct in sorted(routes, key=lambda r: (r[2], -r[1].prefixlen, r[0], r[1])):
        if _expired(cancelled, deadline):
            return []
        if (
            not direct
            or not 1 <= net.prefixlen <= 30
            or _LAN_DEVICE.fullmatch(name) is None
            or not physical_device(name)
        ):
            continue
        if name not in source_by_device:
            try:
                source_by_device[name] = interface_ipv4(name)
            except (OSError, ValueError):
                source_by_device[name] = None
        source = source_by_device[name]
        if source is None or not _private(source) or source not in net:
            continue
        # Never wander through all hosts of a large home or corporate route.
        # The target /24 is the exact slice containing our own interface IP.
        scope = net if net.prefixlen >= 24 else ipaddress.IPv4Network((source, 24), strict=False)
        if not any(scope.subnet_of(private) for private in _PRIVATE):
            continue
        for address in scope.hosts():
            if _expired(cancelled, deadline):
                return []
            if address == source or address in seen:
                continue
            # A more-specific route (for example a VPN or gateway) must not
            # turn the LAN probe into a remote network probe. Ambiguous
            # equal-priority competing routes are ignored as well.
            matching = []
            for route in routes:
                if _expired(cancelled, deadline):
                    return []
                if address in route[1]:
                    matching.append(route)
            best = min((-r[1].prefixlen, r[2]) for r in matching)
            winners = [r for r in matching if (-r[1].prefixlen, r[2]) == best]
            if any(r[0] != name or not r[3] for r in winners):
                continue
            seen.add(address)
            candidates.append((str(address), str(source), name))
            if len(candidates) >= MAX_TARGETS:
                return candidates
    return candidates


def _probe(address, source, device, timeout):
    try:
        # Numeric IPv4 only; bind to the local source address selected from
        # the directly connected route. No SMB bytes are ever transmitted.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            # If interface binding is unsupported or denied, fail closed.
            # Linux kernels >=5.7 permit an unprivileged initial binding.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode('ascii') + b'\0')
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1)
            sock.bind((source, 0))
            return sock.connect_ex((address, 445)) in (0, errno.EISCONN)
    except (OSError, AttributeError):
        return False


def discover_smb_servers(cancelled=lambda: False):
    """Return possible SMB hosts in the directly connected private IPv4 LAN."""
    deadline = time.monotonic() + SCAN_TIMEOUT
    if cancelled():
        return []
    try:
        with open('/proc/net/route', encoding='ascii', errors='surrogateescape') as routes:
            data = routes.read(65537)
            if len(data) > 65536:
                return []
            targets = _targets(data, _interface_ipv4, _physical_device, cancelled, deadline)
    except (OSError, ValueError, ImportError):
        return []
    if not targets or _expired(cancelled, deadline):
        return []

    def check(target):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or cancelled():
            return None
        address, source, device = target
        if _probe(address, source, device, min(PROBE_TIMEOUT, remaining)):
            return address
        return None

    found = set()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(check, target) for target in targets]
        try:
            for future in as_completed(futures, timeout=max(0, deadline - time.monotonic())):
                if cancelled():
                    break
                address = future.result()
                if address:
                    found.add(address)
        except FuturesTimeout:
            pass
        finally:
            for future in futures:
                future.cancel()
    if cancelled():
        return []
    return [{'name': address, 'address': address} for address in sorted(found, key=ipaddress.IPv4Address)]
