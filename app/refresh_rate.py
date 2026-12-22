"""KDE Wayland display-mode lease, independent from the GUI process.

Only numeric mode IDs enumerated on the single active connector are used. A
private pipe owns the lease: even a SIGKILL of the GUI closes it and restores
the original mode. The helper does not import Qt; it addresses the same Wayland session.
"""

import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
import time

# Keep NTSC and integer families distinct; KScreen reports float32 Hz.
RATES = (
    24000 / 1001,
    24.0,
    25.0,
    30000 / 1001,
    30.0,
    48000 / 1001,
    48.0,
    50.0,
    60000 / 1001,
    60.0,
    100.0,
    120000 / 1001,
    120.0,
)
TOL = 0.006
MODE_ID = re.compile(r'[0-9]{1,10}\Z')
CONNECTOR = re.compile(r'(?:HDMI-A|DP|eDP)-[0-9]+(?:-[0-9]+)*\Z')


def rate(value):
    """No guessing from labels like Plex's '24p' or a wildly varying FPS."""
    try:
        fraction = str(value).split('/')
        value = (
            float(fraction[0])
            if len(fraction) == 1
            else float(fraction[0]) / float(fraction[1])
            if len(fraction) == 2
            else 0
        )
        if not math.isfinite(value):
            return 0
        match = min(RATES, key=lambda x: abs(x - value))
        return match if abs(match - value) <= TOL else 0
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return 0


def stream_rate(streams, plex):
    """Fallback from the *selected* direct-play source, never the listing."""
    vid = next(
        (
            s
            for s in streams
            if isinstance(s, dict)
            and (
                str(s.get('streamType')) == '1'
                if plex
                else s.get('Type') == 'Video' and not s.get('IsExternal') and not s.get('IsAttachedPic')
            )
        ),
        {},
    )
    if vid.get('IsInterlaced') or str(vid.get('scanType', '')).lower() == 'interlaced':
        return -1
    if str(vid.get('frameRateMode') or vid.get('FrameRateMode') or '').lower() in ('vfr', 'variable'):
        return -1
    avg, nominal = (vid.get('frameRate'), None) if plex else (vid.get('AverageFrameRate'), vid.get('RealFrameRate'))
    # Nonstandard/variable average or two nominally different clocks: leave alone.
    if avg not in (0, 0.0, '0', '0.0', None, '') and not rate(avg):
        return -1
    if rate(avg) and rate(nominal) and rate(avg) != rate(nominal):
        return -1
    return rate(avg) or rate(nominal)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def snapshot(data, identity):
    rows = data.get('outputs', [])
    if not isinstance(rows, list) or not all(isinstance(o, dict) for o in rows):
        return None
    active = [o for o in rows if o.get('enabled', True) and o.get('connected') is not False]
    if len(active) != 1:
        return None
    o = active[0]
    name = o.get('name', '')
    if (
        o.get('connected') is not True
        or o.get('enabled') is not True
        or o.get('clones')
        or o.get('replicationSource')
        or o.get('followPreferredMode')
        or not isinstance(name, str)
        or not CONNECTOR.fullmatch(name)
        or not identity
    ):
        return None
    modes = o.get('modes') or []
    if not isinstance(modes, list) or not all(isinstance(m, dict) for m in modes):
        return None
    modes = sorted(modes, key=lambda m: str(m.get('id')))
    by = {str(m.get('id', '')): m for m in modes}
    current = str(o.get('currentModeId', ''))
    if len(by) != len(modes) or current not in by or not MODE_ID.fullmatch(current):
        return None
    size = by[current].get('size') or {}
    if not isinstance(size, dict) or not all(isinstance(size.get(k), int) and size[k] > 0 for k in ('width', 'height')):
        return None
    # Guard the real panel (EDID), full capabilities/mode table, desktop layout,
    # color settings and manual overrides. Do not retain EDID or profile paths.
    config = {k: v for k, v in o.items() if k not in ('currentModeId', 'modes')}
    fingerprint = digest([identity, config, modes])
    panel = digest([identity, name, o.get('id'), modes, size])
    return (
        name,
        current,
        fingerprint,
        {k: m for k, m in by.items() if m.get('size') == size and MODE_ID.fullmatch(k)},
        panel,
    )


def matching(view, fps):
    if not view or not rate(fps):
        return None
    _, cur, _, modes, _ = view
    out = []
    for mid, mode in modes.items():
        try:
            hz = float(mode.get('refreshRate'))
        except (ValueError, TypeError):
            continue
        if (
            not math.isfinite(hz)
            or hz <= 0
            or hz > 500
            or 'interlac' in str(mode.get('name', '')).lower()
            or mode.get('interlaced')
        ):
            continue
        multiple = round(hz / fps)
        if 1 <= multiple <= 5 and abs(hz - multiple * fps) <= TOL:
            if mid == cur:
                return mid
            out.append((multiple, int(mid), mid))
    return min(out)[2] if out else None


class LostOutput(Exception):
    """KDE positively reports the previous single active configuration is gone."""


class Doctor:
    executable = '/usr/bin/kscreen-doctor'

    @staticmethod
    def system_id(name):
        # Same connector + same EDID AND same Wayland compositor instance.
        # Nothing gets applied to a replacement monitor, login or other session.
        try:
            root = Path(os.environ['XDG_RUNTIME_DIR'])
            wd = os.environ['WAYLAND_DISPLAY']
            if Path(wd).name != wd or not wd:
                return None
            session = (root / wd).stat()
            if not stat.S_ISSOCK(session.st_mode):
                return None
            matches = [
                p
                for p in Path('/sys/class/drm').glob('card*-' + name)
                if (p / 'status').read_text().strip() == 'connected'
            ]
            if len(matches) != 1:
                return None
            edid = (matches[0] / 'edid').read_bytes()
            if len(edid) < 128 or not edid.startswith(b'\x00\xff\xff\xff\xff\xff\xff\x00'):
                return None
            return [session.st_dev, session.st_ino, hashlib.sha256(edid).hexdigest()]
        except (OSError, ValueError, KeyError):
            return None

    def read(self):
        b = subprocess.run([self.executable, '-j'], capture_output=True, timeout=3, check=True)
        data = json.loads(b.stdout)
        if not isinstance(data, dict):
            return None
        active = [
            o
            for o in data.get('outputs', [])
            if isinstance(o, dict) and o.get('enabled', True) and o.get('connected') is not False
        ]
        if len(active) != 1:
            raise LostOutput()
        name = active[0].get('name')
        if not isinstance(name, str) or not CONNECTOR.fullmatch(name):
            return None
        return snapshot(data, self.system_id(name))

    def apply(self, view, mode):
        if mode not in view[3]:
            return False
        # The connector name is safer than an ephemeral numerical output ordinal.
        subprocess.run(
            [self.executable, 'output.' + view[0] + '.mode.' + mode], capture_output=True, timeout=4, check=True
        )
        return True


class Lease:
    """All calls serialized. Journal-before-write covers lost replies/GUI crashes."""

    def __init__(self, doctor, journal, emit=lambda line: None):
        self.doctor = doctor
        self.path = journal
        self.record = None
        self.blocked = False
        self.restore_submitted = False
        self.restore_connector = ''
        self.emit = emit
        self.events_left = 16

    def audit(self, event, source=None, target=None):
        # Numeric IDs only. Never pass connector identity, metadata or exception text.
        if self.events_left <= 0:
            return
        self.events_left -= 1
        modes = ''.join(
            ' ' + key + '=' + mode
            for key, mode in (('from', source), ('to', target))
            if isinstance(mode, str) and MODE_ID.fullmatch(mode)
        )
        with contextlib.suppress(OSError):
            self.emit('MarqueeDisplay ' + event + modes)

    def save(self, r):
        if r != self.record:
            self.restore_submitted = False
        if not r:
            self.path.unlink(missing_ok=True)
        else:
            tmp = self.path.with_suffix('.tmp')
            with tmp.open('w') as f:
                json.dump(r, f)
            tmp.replace(self.path)
        self.record = r

    def recover(self):
        try:
            r = json.loads(self.path.read_text())
            if (
                not isinstance(r, dict)
                or set(r) != {'guard', 'original', 'owned', 'pending'}
                or not all(isinstance(v, str) for v in r.values())
                or not MODE_ID.fullmatch(r['original'])
                or not MODE_ID.fullmatch(r['owned'])
                or (r['pending'] and not MODE_ID.fullmatch(r['pending']))
            ):
                self.save(None)
                return
            self.record = r
            self.restore()
        except FileNotFoundError:
            pass

    def read(self):
        try:
            return self.doctor.read()
        except LostOutput:
            self.save(None)
            self.blocked = True
            return None

    def restore(self, changing=lambda: None):
        r = self.record
        if not r:
            return
        v = self.read()
        if not v:
            return  # incomplete reply: retry, not proof of an override
        if v[2] != r['guard'] or r['original'] not in v[3]:
            self.audit('restore-skipped-configuration-changed', target=v[1])
            self.save(None)
            return
        if v[1] == r['original']:
            restored = self.restore_submitted
            if restored:
                self.audit('restore-confirmed', target=v[1])
            self.save(None)
            return restored
        if v[1] not in (r['owned'], r['pending']):
            self.audit('restore-skipped-external-mode', r['owned'], v[1])
            self.save(None)
            return  # user's own mode
        # A compositor may accept a modeset before its current mode catches up.
        # Re-sending the same write can renew the HDMI handshake. After one
        # request, only read back; an unresolved journal is left for a future
        # independently guarded recovery. This also covers a lost apply reply.
        if self.restore_submitted:
            return False
        self.restore_submitted = True
        self.restore_connector = v[0]
        self.audit('restore-requested', v[1], r['original'])
        changing()
        self.doctor.apply(v, r['original'])
        check = self.read()
        # Missing/indeterminate acknowledgement: keep both sides of any in-flight
        # write. A subsequent guarded restore can distinguish success from timeout.
        if check and (
            check[2] != r['guard'] or check[1] == r['original'] or check[1] not in (r['owned'], r['pending'])
        ):
            self.save(None)

        restored = bool(check and check[2] == r['guard'] and check[1] == r['original'])
        if restored:
            self.audit('restore-confirmed', target=r['original'])
        return restored

    def set(self, fps, current=lambda: True, changing=lambda: None):
        if self.blocked or not rate(fps) or not current():
            return
        v = self.read()
        if not v or not current():
            return
        r = self.record
        if r and (v[2] != r['guard'] or v[1] != r['owned'] or r['pending']):
            result = self.restore(changing)
            self.blocked = True
            return result
        target = matching(v, fps)
        if not target:
            # No matching mode for the new title: don't leave previous title's Hz.
            return self.restore(changing)
        if target == v[1]:
            return
        confirm = self.read()
        if not confirm or confirm[:3] != v[:3] or not current():
            return
        origin = r['original'] if r else v[1]
        # Record both possible outcomes of this single command. A timeout/crash
        # switching 23.976 -> 25 may leave either mode active; both owe 60.
        self.save({'guard': v[2], 'original': origin, 'owned': v[1], 'pending': target})
        self.audit('match-requested', v[1], target)
        changing()
        self.doctor.apply(v, target)
        check = self.read()
        if not check:
            return
        if check[2] == v[2] and check[1] == target:
            self.audit('match-confirmed', v[1], target)
            self.save(None if origin == target else {'guard': v[2], 'original': origin, 'owned': target, 'pending': ''})
            return True
        elif check[4] == v[4] and check[1] == target and origin in check[3]:
            # Driver changed color/layout during modeset: back out immediately.
            # Only touch our Hz, never write HDR/scale/etc over a manual change.
            self.save({'guard': check[2], 'original': origin, 'owned': target, 'pending': ''})
            self.restore()
            self.blocked = True
        elif check[:3] == v[:3]:
            self.save(r)  # Tried but did not change: previous ownership still valid.
            self.blocked = True
        else:
            self.save(None)
            self.blocked = True


def private_dir():
    root = Path(os.environ.get('XDG_RUNTIME_DIR', ''))
    st = root.stat()
    if not root.is_absolute() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise OSError('not a private runtime')
    folder = root / 'marquee-refresh'
    folder.mkdir(mode=0o700, exist_ok=True)
    st = folder.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise OSError('unsafe lease directory')
    return folder


ERRORS = (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError)


def supervise(lease, lines, reply=lambda token, status: None, *, settle=3.0, drain=0.25):
    cv = threading.Condition()
    state = [0, 0.0, False, 0, math.inf]

    def receive():
        try:
            for line in lines:
                fields = line.strip().split()
                # New client: request id, FPS, last monotonic instant at which a
                # new modeset may START. A timed-out inspection cannot blink later.
                if len(fields) == 3:
                    try:
                        token = int(fields[0])
                        fps = rate(fields[1])
                        deadline = float(fields[2])
                        if not 0 < token < 2**53 or not math.isfinite(deadline):
                            continue
                    except ValueError:
                        continue
                elif len(fields) == 1:
                    token, fps, deadline = 0, rate(fields[0]), math.inf
                else:
                    continue
                with cv:
                    state[:] = [state[0] + 1, fps, False, token, deadline]
                    cv.notify_all()
        finally:
            with cv:
                state[2] = True
                cv.notify_all()

    threading.Thread(target=receive, daemon=True).start()
    last_modeset = None
    # If e.g. the whole desktop scope was killed, recover before a new lease.
    try:
        lease.recover()
        if lease.record:
            return
        seen = 0
        while True:
            with cv:
                cv.wait_for(lambda: state[2] or state[0] != seen)
                if state[2]:
                    break
                seen, fps, _, token, deadline = state
            changing = False

            def announce():
                nonlocal changing, last_modeset
                changing = True
                last_modeset = time.monotonic()
                reply(token, 'changing')

            changed = lease.set(
                fps, lambda: not state[2] and state[0] == seen and time.monotonic() < deadline, announce
            )
            # 'changed' means KDE read back the target, NOT that the projector is lit.
            reply(token, 'changed' if changed else 'unconfirmed' if changing else 'same')
    finally:
        # Returning Home may happen before the projector has settled at the
        # requested cadence. Never send the reverse modeset into that first
        # HDMI handshake. After normal playback, leave a short media-drain
        # interval for the Home surface to replace the old video surface.
        if lease.record and last_modeset is not None and not lease.restore_submitted:
            time.sleep(max(drain, settle - (time.monotonic() - last_modeset)))
        # Observe delayed acknowledgement without retriggering HDMI. The
        # same lease issues at most one restore request; keep unresolved state.
        for delay in (0, 0.25, 0.5, 0.75):
            if not lease.record:
                break
            time.sleep(delay)
            with contextlib.suppress(*ERRORS):
                if lease.restore():
                    reply(0, f'restored {time.monotonic()} {lease.restore_connector}')
        if lease.record and lease.restore_submitted:
            lease.audit('restore-unconfirmed', target=lease.record['original'])


def main():
    if (
        sys.platform != 'linux'
        or os.environ.get('XDG_SESSION_TYPE') != 'wayland'
        or 'kde' not in os.environ.get('XDG_CURRENT_DESKTOP', '').lower().split(':')
        or not os.access(Doctor.executable, os.X_OK)
    ):
        return
    os.umask(0o077)
    try:
        folder = private_dir()
        with (folder / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            supervise(
                Lease(Doctor(), folder / 'lease.json', lambda line: print(line, file=sys.stderr, flush=True)),
                sys.stdin,
                lambda token, status: print(f'{token} {status}', flush=True),
            )
    except ERRORS:
        pass  # No helper or supported configuration: playback is unaffected.


if __name__ == '__main__':
    main()
