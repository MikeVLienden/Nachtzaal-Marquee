"""Read-only inventory of HDMI sink and driver. No output mode is selected."""

import ctypes as C
import json
import os
import struct
from fractions import Fraction
from pathlib import Path
import re

CONNECTOR = re.compile(r'(card[0-9]+)-(HDMI-A|DP)-([0-9]+)')
HDMI_PROPERTIES = {
    'NV_HDMI_VSIF_METADATA',
    'DOLBY_VISION_OUTPUT_METADATA',
    'HDR_OUTPUT_METADATA',
    'HDR10PLUS_VSIF',
    'max bpc',
    'Colorspace',
}


def edid_caps(raw):
    """Report what was advertised, not what the link is sending."""

    def unknown(state):
        return dict(edid=state, dolby_vision='unknown', hdr10_pq=None)

    if not raw:
        return unknown('missing')
    if (
        len(raw) < 128
        or len(raw) % 128
        or len(raw) > 32768
        or raw[:8] != bytes.fromhex('00 ff ff ff ff ff ff 00')
        or len(raw) < 128 * (1 + raw[126])
    ):
        return unknown('invalid')
    pq, dv = False, []
    for off in range(0, len(raw), 128):
        b = raw[off : off + 128]
        if sum(b) % 256:
            return unknown('invalid')
        if not off or b[0] != 2 or b[1] < 3 or not b[2]:
            continue
        end = b[2]
        if not 4 <= end <= 127:
            return unknown('invalid')
        i = 4
        while i < end:
            tag, n = b[i] >> 5, b[i] & 31
            if i + n + 1 > end:
                return unknown('invalid')
            data = b[i + 1 : i + 1 + n]
            i += 1 + n
            if tag != 7:
                continue
            if len(data) >= 3 and data[0] == 6:
                pq |= bool(data[1] & 4 and data[2] & 1)
            if data[:4] == bytes.fromhex('01 46 d0 00'):
                dv.append(data)
    outcome = 'not-advertised'
    if len(dv) > 1:
        outcome = 'unknown'
    elif dv:
        data = dv[0]
        if len(data) >= 11 and data[4] >> 5 == 2:
            outcome = 'standard' if data[6] & 3 >= 2 else 'low-latency-only'
        elif len(data) == 11 and data[4] >> 5 == 1 and data[7] & 3 == 1 and ((data[4] >> 2) & 7) + 2 >= 4:
            outcome = 'standard'
        else:
            outcome = 'advertised-other'
    return dict(edid='valid', dolby_vision=outcome, hdr10_pq=pq)


class Resources(C.Structure):
    _fields_ = [
        ('count_fbs', C.c_int),
        ('fbs', C.c_void_p),
        ('count_crtcs', C.c_int),
        ('crtcs', C.c_void_p),
        ('count_connectors', C.c_int),
        ('connectors', C.POINTER(C.c_uint32)),
    ]


class Mode(C.Structure):
    _fields_ = (
        [('clock', C.c_uint32)]
        + [
            (k, C.c_uint16)
            for k in (
                'hdisplay',
                'hsync_start',
                'hsync_end',
                'htotal',
                'hskew',
                'vdisplay',
                'vsync_start',
                'vsync_end',
                'vtotal',
                'vscan',
            )
        ]
        + [(k, C.c_uint32) for k in ('vrefresh', 'flags', 'type')]
        + [('name', C.c_char * 32)]
    )


class Connector(C.Structure):
    _fields_ = [(k, C.c_uint32) for k in ('id', 'encoder_id', 'type', 'type_id')] + [
        ('connection', C.c_int),
        ('mm_width', C.c_uint32),
        ('mm_height', C.c_uint32),
        ('subpixel', C.c_int),
        ('count_modes', C.c_int),
        ('modes', C.POINTER(Mode)),
    ]


class PropertyBlob(C.Structure):
    _fields_ = [('id', C.c_uint32), ('length', C.c_uint32), ('data', C.c_void_p)]


CADENCES = tuple(
    Fraction(n, d)
    for n, d in (
        (24000, 1001),
        (24, 1),
        (25, 1),
        (30000, 1001),
        (30, 1),
        (48000, 1001),
        (48, 1),
        (50, 1),
        (60000, 1001),
        (60, 1),
        (100, 1),
        (120000, 1001),
        (120, 1),
    )
)


def mode_rate(m):
    # Reject interlaced, double-clocked, 3D or otherwise transformed timings.
    if (
        m.vscan > 1
        or m.flags & (0x10 | 0x20 | 0x1000 | 0x2000 | 0x7C000)
        or not 1 <= m.clock <= 3000000
        or not 0 < m.hdisplay < m.htotal <= 16384
        or not 0 < m.vdisplay < m.vtotal <= 16384
    ):
        return None
    return Fraction(m.clock * 1000, m.htotal * m.vtotal)


def choose_4k_mode(modes, fps):
    """Return exact KMS list index, not the rounded vrefresh printed by DRM."""
    if fps not in CADENCES:
        return None
    matches = []
    for index, m in enumerate(modes):
        if (m.hdisplay, m.vdisplay) != (3840, 2160) or not mode_rate(m):
            continue
        error = abs(m.clock * 1000 - fps * m.htotal * m.vtotal)
        if error <= 1000:  # Linux modeline pixel clock uses whole kHz.
            matches.append((error, not bool(m.type & 8), index))
    return min(matches)[-1] if matches else None


def describe_mode(raw):
    if not raw or len(raw) != C.sizeof(Mode):
        return ''
    m = Mode.from_buffer_copy(raw)
    hz = mode_rate(m)
    if not hz:
        return ''
    nominal = min(CADENCES, key=lambda x: abs(x - hz))
    if abs(m.clock * 1000 - nominal * m.htotal * m.vtotal) <= 1000:
        hz = nominal
    return f'{m.hdisplay}×{m.vdisplay} · {float(hz):.3f}'.rstrip('0').rstrip('.') + ' Hz'


def configured_signal(values, read_blob):
    """KMS state, never evidence of what the sink locked onto."""
    if values.get('HDR10PLUS_VSIF') or values.get('DOLBY_VISION_OUTPUT_METADATA'):
        return 'other'
    if values.get('NV_HDMI_VSIF_METADATA'):
        data = read_blob(values['NV_HDMI_VSIF_METADATA'])
        if data and len(data) == 27 and data.startswith(bytes.fromhex('46 d0 00 02')):
            return 'dolby-vision-requested'
        return 'other'
    if 'HDR_OUTPUT_METADATA' not in values:
        return 'unknown'
    if not values['HDR_OUTPUT_METADATA']:
        return 'sdr-requested'
    data = read_blob(values['HDR_OUTPUT_METADATA'])
    # UAPI struct hdr_output_metadata: u32 discriminator, then HDMI type-1
    # infoframe (u8 EOTF, u8 static descriptor type, remaining mastering fields).
    if data and len(data) == 32 and struct.unpack_from('=I', data)[0] == 0:
        if data[4:6] == b'\x02\x00':
            return 'hdr10-requested'
        if data[4:6] == b'\x03\x00':
            return 'hlg-requested'
    return 'unknown'


class ObjectProperties(C.Structure):
    _fields_ = [('count', C.c_uint32), ('ids', C.POINTER(C.c_uint32)), ('values', C.POINTER(C.c_uint64))]


class PropertyPrefix(C.Structure):
    _fields_ = [('id', C.c_uint32), ('flags', C.c_uint32), ('name', C.c_char * 32)]


def drm_properties(device, kind, number):
    """Read connector property names, without taking display ownership."""
    drm = C.CDLL('libdrm.so.2')

    def bind(name, result, *args):
        f = getattr(drm, name)
        f.argtypes, f.restype = args, result
        return f

    resources = bind('drmModeGetResources', C.POINTER(Resources), C.c_int)
    free_resources = bind('drmModeFreeResources', None, C.POINTER(Resources))
    connector = bind('drmModeGetConnectorCurrent', C.POINTER(Connector), C.c_int, C.c_uint32)
    free_connector = bind('drmModeFreeConnector', None, C.POINTER(Connector))
    object_props = bind('drmModeObjectGetProperties', C.POINTER(ObjectProperties), C.c_int, C.c_uint32, C.c_uint32)
    free_props = bind('drmModeFreeObjectProperties', None, C.POINTER(ObjectProperties))
    prop = bind('drmModeGetProperty', C.POINTER(PropertyPrefix), C.c_int, C.c_uint32)
    free_prop = bind('drmModeFreeProperty', None, C.POINTER(PropertyPrefix))
    blob = bind('drmModeGetPropertyBlob', C.POINTER(PropertyBlob), C.c_int, C.c_uint32)
    free_blob = bind('drmModeFreePropertyBlob', None, C.POINTER(PropertyBlob))
    cap = bind('drmSetClientCap', C.c_int, C.c_int, C.c_uint64, C.c_uint64)

    fd = os.open(device, os.O_RDONLY | os.O_CLOEXEC)

    def read_blob(blob_id):
        if not 0 < blob_id <= 0xFFFFFFFF:
            return None
        b = blob(fd, blob_id)
        if not b:
            return None
        try:
            if b.contents.data and 0 < b.contents.length <= 1024:
                return C.string_at(b.contents.data, b.contents.length)
        finally:
            free_blob(b)

    def get_values(obj, kind):
        ps = object_props(fd, obj, kind)
        if not ps:
            return {}
        try:
            out = {}
            for j in range(min(ps.contents.count, 512)):
                p = prop(fd, ps.contents.ids[j])
                if p:
                    try:
                        name = p.contents.name.decode('ascii', 'replace')
                        if name in HDMI_PROPERTIES or name in {'ACTIVE', 'MODE_ID', 'CRTC_ID'}:
                            out[name] = ps.contents.values[j]
                    finally:
                        free_prop(p)
            return out
        finally:
            free_props(ps)

    try:
        # Atomic visibility is per file descriptor; this does not change display state.
        atomic = cap(fd, 3, 1) == 0  # DRM_CLIENT_CAP_ATOMIC
        res = resources(fd)
        if not res:
            return dict(kms='unavailable', properties=[])
        try:
            expected_type = {'HDMI-A': 11, 'DP': 10}[kind]
            for i in range(min(res.contents.count_connectors, 128)):
                c = connector(fd, res.contents.connectors[i])
                if not c:
                    continue
                try:
                    if (c.contents.type, c.contents.type_id) != (expected_type, number):
                        continue
                    vals = get_values(c.contents.id, 0xC0C0C0C0)  # connector
                    result = dict(
                        kms='atomic' if atomic else 'legacy', properties=sorted(vals.keys() & HDMI_PROPERTIES)
                    )
                    if atomic and vals.get('CRTC_ID'):
                        crtc = get_values(vals['CRTC_ID'], 0xCCCCCCCC)
                        if crtc.get('ACTIVE') and crtc.get('MODE_ID'):
                            result['mode'] = describe_mode(read_blob(crtc['MODE_ID']))
                            result['signal'] = configured_signal(vals, read_blob)
                    return result
                finally:
                    free_connector(c)
        finally:
            free_resources(res)
        return dict(kms='unavailable', properties=[])
    finally:
        os.close(fd)


def inventory(sysfs=Path('/sys/class/drm'), devdir=Path('/dev/dri'), read_props=drm_properties):
    rows = []
    for entry in sorted(sysfs.glob('card*-*'))[:64]:
        m = CONNECTOR.fullmatch(entry.name)
        if not m:
            continue
        try:
            if (entry / 'status').read_text().strip() != 'connected':
                continue
        except OSError:
            continue
        try:
            # Do not log, return, or persist the raw EDID and display serial.
            with (entry / 'edid').open('rb') as f:
                caps = edid_caps(f.read(32769))
        except OSError:
            caps = edid_caps(b'')
        try:
            props = read_props(devdir / m[1], m[2], int(m[3]))
        except (OSError, AttributeError):
            props = dict(kms='unavailable', properties=[])
        rows.append(dict(connector=entry.name, **caps, **props))
        if len(rows) == 16:
            break
    return rows


_DV_STATES = (
    'scheduled',
    'output-count',
    'lost-owner',
    'unsupported-route',
    'status-error',
    'fixture-or-gbm',
    'preflight-refused',
    'draw-failed',
    'present-failed',
    'committed',
    'timer-failed',
    'restore-failed',
    'restored',
)


def dv_test_result(path=Path('/run/nachtzaal/dv-test-result')):
    """Read only fixed monitor states; never relay arbitrary system log lines."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            import stat

            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return {}
            raw = os.read(fd, 113).decode('ascii')
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        return {}
    m = re.fullmatch(r'([a-z-]{1,24}) (-?[0-9]{1,5}) ([0-6])\n', raw)
    if not m or m[1] not in _DV_STATES or not -4095 <= int(m[2]) <= 0:
        return {}
    return {'state': m[1], 'errno': int(m[2]), 'frames': int(m[3])}


if __name__ == '__main__':
    print(json.dumps({'sink_lock': 'not-measured', 'connectors': inventory()}, indent=2))
