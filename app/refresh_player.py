"""One display-cadence lease for a foreground native video, never for games."""

import os
from pathlib import Path
import subprocess
import sys
import time
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from .link_guard import RestoreFlapGuard
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer
from .refresh_rate import rate


def native_fps(player):
    """Read the selected stream, not GUI timing, container filename or genres."""
    try:
        index = player.activeVideoTrack()
        tracks = player.videoTracks()
        if 0 <= index < len(tracks):
            value = tracks[index].value(QMediaMetaData.Key.VideoFrameRate)
            if value:
                return value
        sink = player.videoSink()
        frame = sink.videoFrame() if sink else None
        if frame and frame.isValid():
            value = frame.surfaceFormat().frameRate()
            if value:
                return value
        return player.metaData().value(QMediaMetaData.Key.VideoFrameRate) or 0
    except (RuntimeError, TypeError, AttributeError):
        return 0


# HDMI LA quotes a typical 1–3 s visible blackout. KDE reports source state
# only; it has no signal that pixels are visible on this projector.
SETTLE = 3.0
LIMIT = 4.5
PROBE_LIMIT = 1.0


class PlayerCadence:
    def __init__(self, parent, allowed, unstable=None):
        self.allowed = allowed
        self.unstable = unstable
        self.link = RestoreFlapGuard()
        # Bounded observation after a real restore; uses existing Wayland
        # screen announcements (including Qt's placeholder), not kscreen-doctor.
        self.probe = QTimer(parent)
        self.probe.setInterval(250)
        self.probe.timeout.connect(self._observe_link)
        self.probeUntil = 0
        self.proc = None
        self.retiring = None
        self.sent = 0
        self.url = QUrl()
        self.hint = 0
        self.lastSync = -1000.0
        self.holding = False
        self.ticket = 0
        self.answers = b''
        self.phase = 'ready'
        self.clock = time.monotonic
        self.grace = QTimer(parent)
        self.grace.setSingleShot(True)
        self.grace.timeout.connect(self.release)
        # Normally there is nothing to recover. Starting this short-lived child
        # only when a journal survived avoids touching a display on startup.
        root = os.environ.get('XDG_RUNTIME_DIR', '')
        if allowed and root and (Path(root) / 'marquee-refresh' / 'lease.json').is_file():
            self._open()
            self.release()

    def _open(self):
        if not self.allowed or self.restoring():
            return False
        if self.proc:
            return self.proc.poll() is None
        try:
            self.proc = subprocess.Popen(
                [sys.executable, '-m', 'app.refresh_rate'],
                cwd=str(Path(__file__).resolve().parent.parent),
                stdin=subprocess.PIPE,
                # The helper's bounded numeric mode breadcrumbs are diagnostic stderr.
                stdout=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
            )
            os.set_blocking(self.proc.stdout.fileno(), False)
            self.answers = b''
            return True
        except OSError:
            self.release()
            return False

    def restoring(self):
        if self.retiring and self.retiring.poll() is None:
            return True
        if self.retiring and self.retiring.stdout:
            # The user may open another item while the previous HDMI restore
            # is finishing. Keep its actual timestamp, not the next launch time.
            try:
                for line in (self.retiring.stdout.read() or b'').splitlines():
                    if line.startswith(b'0 restored '):
                        parts = line.split()
                        when = float(parts[2])
                        if self.lastSync < when <= self.clock():
                            self.lastSync = when
                            if self.probe.isActive() and len(parts) == 4:
                                self.link.arm(when, parts[3].decode('ascii'))
            except (OSError, ValueError):
                pass
            self.retiring.stdout.close()
        self.retiring = None
        return False

    def _observe_link(self):
        now = self.clock()
        if now >= self.probeUntil or self.proc:
            self.probe.stop()
            self.link.clear()
            return
        if self.restoring():
            return
        if not self.link.connector:
            self.probe.stop()
            return
        app = QGuiApplication.instance()
        if app and self.link.sample(now, [s.name() for s in app.screens()]):
            self.probe.stop()
            if self.unstable:
                self.unstable()

    def expect(self, url, hint):
        self.probe.stop()
        self.link.clear()
        self.ticket += 1
        self.url = QUrl(url)
        self.hint = hint
        self.phase = 'probe'
        self.since = self.clock()
        self.settled = 0
        self.requested = 0
        if not self.allowed:
            self.release()
            return False
        return True

    def _reply(self):
        try:
            # Pipes carry tiny, trusted messages; never block Qt or a frame.
            chunk = os.read(self.proc.stdout.fileno(), 4096)
            if not chunk:
                return 'closed'
            self.answers += chunk
        except BlockingIOError:
            pass
        except (OSError, ValueError, AttributeError):
            return 'closed'
        last = ''
        while b'\n' in self.answers:
            line, self.answers = self.answers.split(b'\n', 1)
            key, _, status = line.partition(b' ')
            if key == str(self.ticket).encode():
                last = status.decode('ascii', errors='ignore')
        return last

    def settle_if_recent(self, now):
        self.settled = self.lastSync + SETTLE
        self.phase = 'settle' if now < self.settled else 'ready'
        return 2 if self.phase == 'settle' else 0

    def without_match(self, now):
        self.release()
        if self.restoring():
            self.phase = 'restore'
            return 1
        return self.settle_if_recent(now)

    def gate(self, player):
        """One short load-only preflight; once ready, never switch this title later.

        0 = play now; 1 = loading/inspecting; 2 = actual HDMI switch/settling.
        Never call play/pause here, never wait on media network I/O in Qt's thread.
        """
        now = self.clock()
        if self.phase == 'ready' or not self.allowed:
            return 0
        if now >= self.since + LIMIT:
            # Don't relinquish a successfully acquired matching mode. If an
            # unanswered apply is in flight, EOF cancels/rolls it back safely.
            if self.phase != 'settle':
                self.release()
            self.phase = 'ready'
            return 0
        if self.phase == 'restore':
            if self.restoring():
                return 1
            return self.settle_if_recent(now)
        if self.phase == 'settle':
            if now < self.settled:
                return 2
            self.phase = 'ready'
            return 0
        if self.phase in ('reply', 'changing'):
            result = self._reply()
            if result in ('changed', 'same'):
                self.sent = self.requested
                if result == 'changed':
                    self.lastSync = now
                return self.settle_if_recent(now)
            if result == 'changing':
                self.phase = 'changing'
            if result in ('closed', 'unconfirmed'):
                moving = self.phase == 'changing' or result == 'unconfirmed'
                self.release()
                if moving:
                    self.phase = 'settle'
                    self.settled = now + SETTLE
                    return 2
                return 0
            return 2 if self.phase == 'changing' else 1
        if not isinstance(player, QMediaPlayer) or self.url.isEmpty() or player.source() != self.url:
            return 1
        if self.restoring():
            return 1
        if self.hint < 0:
            return self.without_match(now)
        raw = native_fps(player)
        fps = rate(raw) or self.hint
        if (raw and not rate(raw)) or (raw and self.hint > 0 and rate(raw) != self.hint):
            return self.without_match(now)
        if not fps:
            if now < self.since + PROBE_LIMIT:
                return 1
            return self.without_match(now)
        self.grace.stop()
        self.holding = False
        if self.sent == fps:
            return self.settle_if_recent(now)
        if self._open():
            try:
                # Reserve enough of the total budget for the sink to come back.
                latest = self.since + LIMIT - SETTLE
                self.proc.stdin.write(f'{self.ticket} {fps:.9f} {latest:.8f}\n'.encode('ascii'))
                self.proc.stdin.flush()
                self.requested = fps
                self.phase = 'reply'
                return 1
            except (OSError, ValueError):
                pass
        self.release()
        return 0

    def transition(self):
        # Only the explicit Previous/Next action may retain the lease briefly.
        # If preparing that next episode stalls/fails, restore unconditionally.
        if self.proc and self.sent:
            self.holding = True
            self.grace.start(3000)

    def left(self):
        self.url = QUrl()
        if not self.holding:
            self.release()

    def disable(self):
        # Opting for a fixed mode still restores an owned mode once, but
        # cancels any observational timer left over from an earlier video.
        self.release()
        self.probe.stop()
        self.link.clear()

    def release(self):
        self.grace.stop()
        self.holding = False
        self.sent = 0
        self.phase = 'ready'
        if self.proc:
            try:
                self.proc.stdin.close()
            except (OSError, ValueError):
                pass
            self.retiring = self.proc
            self.proc = None
            if self.allowed and self.unstable:
                # The child can still be applying/acknowledging the original mode.
                # It is never kept alive for observation, nor is the next film held.
                self.link.clear()
                self.probeUntil = self.clock() + 35.0
                self.probe.start()
