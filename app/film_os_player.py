"""Marquee-side adapter for a local external playback engine.

The transport is private, newline-delimited JSON over a Unix socket.
Neither Qt Multimedia nor this client owns the hardware output in this mode.
"""

import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (
    QCoreApplication,
    QObject,
    Property,
    QProcess,
    QProcessEnvironment,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtNetwork import QLocalSocket

from . import beta_log

MAX_MESSAGE = 16_384
PLAYER_START_MS = 16_000
# The Hades bridge can take 38 seconds and then needs time to release the VT
# and report failure. This timer is only the outer fallback for a dead bridge.
HADES_START_MS = 50_000
AUDIO_CONFIG = Path('/storage/nachtzaal/config/marquee-beelink/hdmi-audio.json')
MPV = Path('/opt/nachtzaal/bin/mpv')
MPV_LOADER = '/usr/lib/ld-linux-x86-64.so.2'
MPV_LIBS = '/usr/lib/x86_64-linux-gnu:/usr/lib:/usr/lib/pulseaudio'
AUDIO_CODES = ('ac3', 'eac3', 'truehd', 'dts', 'dts-hd')
HDMI_DEVICE = re.compile(r'alsa/hdmi:CARD=[A-Za-z0-9_][A-Za-z0-9_.-]{0,62},DEV=(?:0|[1-9][0-9]?)', re.ASCII)


def parse_audio_devices(data):
    found = {}
    for line in data.decode('utf-8', 'replace').splitlines():
        m = re.fullmatch(r"\s*'([^']{1,100})'\s+\((.{1,256})\)\s*", line)
        if not m or not HDMI_DEVICE.fullmatch(m[1]):
            continue
        label = ' '.join(''.join(c for c in m[2] if c.isprintable()).split())
        found.setdefault(m[1], label[:96] or m[1])
        if len(found) == 24:
            break
    return [{'value': key, 'label': desc + ' · ' + key.removeprefix('alsa/hdmi:')} for key, desc in found.items()]


STATE = QMediaPlayer.PlaybackState
STATUS = QMediaPlayer.MediaStatus
STATES = {
    k: v.value
    for k, v in (('playing', STATE.PlayingState), ('paused', STATE.PausedState), ('stopped', STATE.StoppedState))
}
STATUSES = {
    k: v.value
    for k, v in (
        ('loading', STATUS.LoadingMedia),
        ('ready', STATUS.LoadedMedia),
        ('buffering', STATUS.BufferingMedia),
        ('ended', STATUS.EndOfMedia),
    )
}


def relay_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= 8192:
        return False
    try:
        p = urlsplit(url)
        return (
            p.scheme == 'http'
            and p.hostname == '127.0.0.1'
            and p.port is not None
            and 1 <= p.port <= 65535
            and not (p.username or p.password or p.query or p.fragment)
            and p.path.startswith('/')
            and len(p.path) > 1
        )
    except ValueError:
        return False


def _hades_presentation():
    if os.environ.get('NACHTZAAL_HIDE_MARQUEE_PLAYER') != '1':
        return False
    try:
        return 'nachtzaal.player=mpv' not in Path('/proc/cmdline').read_text().split()
    except OSError:
        return False


def native_dolby_vision_available(standalone_image, player):
    # Reuse the existing presentation decision (including explicit mpv boot
    # override) and require the deployed Hades launcher and Kodi executable.
    return bool(
        standalone_image
        and player is not None
        and player.hadesPresentation
        and Path('/opt/nachtzaal/bin/nachtzaal-kodi-session').is_file()
        and Path('/usr/lib/kodi/kodi.bin').is_file()
    )


class FilmOSPlayer(QObject):
    sourceChanged = Signal()
    positionChanged = Signal()
    durationChanged = Signal()
    seekableChanged = Signal()
    playbackStateChanged = Signal()
    mediaStatusChanged = Signal()
    activeAudioTrackChanged = Signal()
    activeSubtitleTrackChanged = Signal()
    tracksChanged = Signal()
    activeTracksChanged = Signal()
    errorOccurred = Signal(int, str)
    returnRequested = Signal()
    audioSettingsChanged = Signal()
    audioSearchFinished = Signal('QVariantList')
    audioSettingsError = Signal(str)
    ownsSeparateWindow = Property(bool, lambda self: True, constant=True)
    hadesPresentation = Property(bool, lambda self: _hades_presentation(), constant=True)

    def __init__(self, path, parent=None, *, transport=None, standalone_image=False):
        super().__init__(parent)
        self.native_dolby_vision = native_dolby_vision_available(standalone_image, self)
        self.beta_mode = 'hades' if self.native_dolby_vision else 'film-os'
        if not Path(path).is_absolute():
            raise ValueError('De Film-OS-spelersocket moet een absoluut pad hebben.')
        self._path = path
        self._source = QUrl()
        self._startup_subtitle_policy = 'manual'
        self._generation = 0
        self._pending = []
        self._buf = bytearray()
        self._position = self._duration = 0
        self._seekable = False
        self._playbackState = STATE.StoppedState.value
        self._mediaStatus = STATUS.NoMedia.value
        self._activeAudioTrack = self._activeSubtitleTrack = -1
        self._audio = []
        self._subtitle = []
        self._tearing_down = False
        self._audio_device, self._audio_codes = self._read_audio_policy()
        self._audio_output = {}
        self._audio_discovered = []
        self._audio_probe = None
        self._wire = transport if transport is not None else QLocalSocket(self)
        self._wire.setReadBufferSize(MAX_MESSAGE * 2)
        self._wire.connected.connect(self._on_connected)
        self._wire.readyRead.connect(self._read)
        self._wire.errorOccurred.connect(lambda _: self._lost())
        self._wire.disconnected.connect(self._lost)
        self._deadline = QTimer(self, singleShot=True)
        self._deadline.timeout.connect(self._lost)

    def _read_audio_policy(self):
        try:
            with AUDIO_CONFIG.open('rb') as stream:
                raw = stream.read(1025)
            if len(raw) > 1024:
                return '', []
            data = json.loads(raw)
            dev, codes = data.get('device'), data.get('passthrough', [])
            if (
                data.get('output') == 'hdmi'
                and isinstance(dev, str)
                and HDMI_DEVICE.fullmatch(dev)
                and isinstance(codes, list)
            ):
                return dev, [c for c in AUDIO_CODES if c in codes]
        except (OSError, ValueError, AttributeError, RecursionError):
            pass
        return '', []

    @Property(bool, constant=True)
    def audioSettingsAvailable(self):
        return MPV.is_file() and AUDIO_CONFIG.parent.parent.is_dir()

    @Property(str, notify=audioSettingsChanged)
    def audioDevice(self):
        return self._audio_device

    @Property('QStringList', notify=audioSettingsChanged)
    def audioPassthrough(self):
        return list(self._audio_codes)

    @Property('QVariantMap', notify=audioSettingsChanged)
    def lastAudioOutput(self):
        return self._audio_output

    @Slot()
    def discoverAudioDevices(self):
        if self._audio_probe is not None:
            return
        if not self.audioSettingsAvailable:
            self.audioSearchFinished.emit([])
            return
        self._probeAudioDevices(retry=True)

    def _probeAudioDevices(self, *, retry):
        proc = QProcess(self)
        self._audio_probe = proc
        captured = bytearray()
        completed = False

        def drain():
            captured.extend(bytes(proc.readAllStandardOutput()))
            if len(captured) > 16384:
                proc.kill()

        def done(*_):
            nonlocal completed
            if completed:
                return
            completed = True
            drain()
            ok = proc.exitStatus() == QProcess.ExitStatus.NormalExit and proc.exitCode() == 0
            devices = parse_audio_devices(captured) if ok and len(captured) <= 16384 else []
            if not devices and retry:
                # HDMI/ALSA may not be ready on the first scan after boot.
                def retry_probe():
                    proc.deleteLater()
                    self._probeAudioDevices(retry=False)

                QTimer.singleShot(350, self, retry_probe)
                return
            self._audio_discovered = devices
            self._audio_probe = None
            proc.deleteLater()
            self.audioSearchFinished.emit(self._audio_discovered)

        proc.readyReadStandardOutput.connect(drain)
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        proc.setStandardErrorFile(os.devnull)
        env = QProcessEnvironment.systemEnvironment()
        env.insert('LC_ALL', 'C')
        proc.setProcessEnvironment(env)
        proc.start(MPV_LOADER, ['--library-path', MPV_LIBS, str(MPV), '--no-config', '--audio-device=help'])
        QTimer.singleShot(2800, proc, lambda: proc.kill() if not completed else None)

    def _save_audio_policy(self, device, codes):
        if not self.audioSettingsAvailable:
            return
        path = AUDIO_CONFIG
        tmp = None
        try:
            path.parent.mkdir(mode=0o700, parents=False, exist_ok=True)
            data = {
                'output': 'hdmi' if device else 'pulse',
                'device': device,
                'passthrough': list(codes) if device else [],
            }
            with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
                tmp = out.name
                json.dump(data, out, separators=(',', ':'))
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        except OSError:
            self.audioSettingsError.emit('Audio-instelling niet opgeslagen.')
            return
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        self._audio_device, self._audio_codes = device, data['passthrough']
        self.audioSettingsChanged.emit()

    @Slot(str)
    def selectAudioDevice(self, device):
        if not device or any(row['value'] == device for row in self._audio_discovered):
            # New hardware starts in PCM. Never assume receiver codec support.
            self._save_audio_policy(device, self._audio_codes if device == self._audio_device else [])

    @Slot()
    def restartInterface(self):
        if os.environ.get('NACHTZAAL_UI_RESTART') == '1':
            QCoreApplication.exit(75)

    @Slot(str, int)
    def setAudioCodecTier(self, family, tier):
        groups = {'Dolby': ('ac3', 'eac3', 'truehd'), 'DTS': ('dts', 'dts-hd')}
        group = groups.get(family)
        if not self._audio_device or group is None or not 0 <= tier <= len(group):
            return
        codes = set(self._audio_codes).difference(group)
        if family == 'Dolby':
            codes.update(group[:tier])
        elif tier:
            codes.add(group[tier - 1])
        self._save_audio_policy(self._audio_device, [c for c in AUDIO_CODES if c in codes])

    @Slot(str)
    def toggleAudioCodec(self, codec):
        if not self._audio_device or codec not in AUDIO_CODES:
            return
        codes = set(self._audio_codes)
        if codec in codes:
            codes.remove(codec)
        else:
            codes.add(codec)
            if codec == 'dts':
                codes.discard('dts-hd')
            if codec == 'dts-hd':
                codes.discard('dts')
        self._save_audio_policy(self._audio_device, [c for c in AUDIO_CODES if c in codes])

    def _set(self, name, value):
        key = '_' + name
        if getattr(self, key) != value:
            setattr(self, key, value)
            getattr(self, name + 'Changed').emit()
            if name in ('activeAudioTrack', 'activeSubtitleTrack'):
                self.activeTracksChanged.emit()

    @Property(int, notify=positionChanged)
    def position(self):
        return self._position

    @Property(int, notify=durationChanged)
    def duration(self):
        return self._duration

    @Property(bool, notify=seekableChanged)
    def seekable(self):
        return self._seekable

    @Property(int, notify=playbackStateChanged)
    def playbackState(self):
        return self._playbackState

    @Property(int, notify=mediaStatusChanged)
    def mediaStatus(self):
        return self._mediaStatus

    @Property(QUrl, notify=sourceChanged)
    def source(self):
        return QUrl(self._source)

    @Slot(str)
    def setStartupSubtitlePolicy(self, policy):
        self._startup_subtitle_policy = (
            policy if policy in ('manual', 'off', 'english', 'english_sdh', 'dutch') else 'manual'
        )

    @source.setter
    def source(self, url):
        policy = self._startup_subtitle_policy
        self._startup_subtitle_policy = 'manual'
        url = QUrl(url)
        if url == self._source:
            return
        if not url.isEmpty() and not relay_url(url.toString(QUrl.ComponentFormattingOption.FullyEncoded)):
            self.errorOccurred.emit(1, 'Ongeldige lokale mediabron.')
            return
        self._pending.clear()
        self._generation += 1
        self._source = url
        self.sourceChanged.emit()
        self._set('position', 0)
        self._set('duration', 0)
        self._set('seekable', False)
        self._set('activeAudioTrack', -1)
        self._set('activeSubtitleTrack', -1)
        self._audio, self._subtitle = [], []
        self._set('playbackState', STATE.StoppedState.value)
        self._set('mediaStatus', STATUS.NoMedia.value if url.isEmpty() else STATUS.LoadingMedia.value)
        self.tracksChanged.emit()
        if url.isEmpty():
            if beta_log.enabled():
                beta_log.emit('player.connection', mode=self.beta_mode, state='disconnected')
            self._deadline.stop()
            self._buf.clear()
            # Closing the connection instructs the player to release its output lease.
            self._wire.disconnectFromServer()
            return
        self._deadline.start(HADES_START_MS if self.hadesPresentation else PLAYER_START_MS)
        options = {'subtitle_policy': policy} if self.hadesPresentation and policy != 'manual' else {}
        self._send('open', url=url.toString(QUrl.ComponentFormattingOption.FullyEncoded), **options)

    @Property(int, notify=activeAudioTrackChanged)
    def activeAudioTrack(self):
        return self._activeAudioTrack

    @activeAudioTrack.setter
    def activeAudioTrack(self, value):
        if 0 <= value < len(self._audio):
            self._send('audio', track=value)

    @Property(int, notify=activeSubtitleTrackChanged)
    def activeSubtitleTrack(self):
        return self._activeSubtitleTrack

    @activeSubtitleTrack.setter
    def activeSubtitleTrack(self, value):
        if -1 <= value < len(self._subtitle):
            self._send('subtitle', track=value)

    def track_labels(self, kind):
        return list(self._audio if kind == 'audio' else self._subtitle if kind == 'subtitle' else ())

    @Slot()
    def play(self):
        self._send('play')

    @Slot()
    def pause(self):
        self._send('pause')

    @Slot()
    def stop(self):
        self._send('stop')

    @Slot(int)
    def setPosition(self, value):
        if self._seekable:
            self._send('seek', position_ms=max(0, min(value, self._duration)))

    def _send(self, op, **args):
        if self._source.isEmpty():
            return
        if len(self._pending) >= 16:
            self._lost()
            return
        if beta_log.enabled():
            beta_log.emit('player.command', mode=self.beta_mode, action=op)
        self._pending.append({'version': 1, 'session': self._generation, 'op': op, **args})
        if self._wire.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self._wire.connectToServer(self._path)
        if self._wire.state() == QLocalSocket.LocalSocketState.ConnectedState:
            self._flush()

    def _on_connected(self):
        if beta_log.enabled():
            beta_log.emit('player.connection', mode=self.beta_mode, state='connected')
        self._flush()

    def _flush(self):
        for msg in self._pending:
            self._wire.write(json.dumps(msg, separators=(',', ':'), ensure_ascii=True).encode() + b'\n')
        self._pending.clear()
        self._wire.flush()

    def _lost(self):
        if self._source.isEmpty() or self._tearing_down:
            return
        self._tearing_down = True
        if beta_log.enabled():
            beta_log.emit('player.connection', mode=self.beta_mode, state='failed')
        self._deadline.stop()
        self._pending.clear()
        self._buf.clear()
        self._wire.abort()
        self._set('playbackState', STATE.StoppedState.value)
        self.errorOccurred.emit(1, 'De lokale Film-OS-speler reageert niet.')
        self._tearing_down = False

    def _read(self):
        self._buf.extend(bytes(self._wire.readAll()))
        while b'\n' in self._buf:
            raw, _, self._buf = self._buf.partition(b'\n')
            if len(raw) > MAX_MESSAGE:
                self._lost()
                return
            try:
                msg = json.loads(raw)
                if isinstance(msg, dict) and msg.get('version') == 1 and msg.get('session') == self._generation:
                    self._snapshot(msg)
            except (TypeError, ValueError):
                self._lost()
                return
        if len(self._buf) > MAX_MESSAGE:
            self._lost()

    def _snapshot(self, msg):
        if msg.get('event') == 'return':
            self.returnRequested.emit()
            return
        if msg.get('event') == 'error':
            self._lost()
            return
        if msg.get('event') != 'state':
            return
        audio_output = msg.get('audio_output')
        if isinstance(audio_output, dict) and audio_output != self._audio_output:
            self._audio_output = audio_output
            self.audioSettingsChanged.emit()
        if msg.get('status') in ('ready', 'buffering', 'ended'):
            self._deadline.stop()
        for wire, prop in (
            ('position_ms', 'position'),
            ('duration_ms', 'duration'),
            ('audio', 'activeAudioTrack'),
            ('subtitle', 'activeSubtitleTrack'),
        ):
            value = msg.get(wire)
            if type(value) is int and (-1 if prop.startswith('active') else 0) <= value <= 2_147_483_647:
                self._set(prop, value)
        if type(msg.get('seekable')) is bool:
            self._set('seekable', msg['seekable'])
        for kind in ('audio', 'subtitle'):
            rows = msg.get(kind + '_tracks')
            if isinstance(rows, list) and len(rows) <= 192 and all(isinstance(s, str) for s in rows):
                key = '_' + kind
                clean = [s[:80] for s in rows]
                if getattr(self, key) != clean:
                    setattr(self, key, clean)
                    self.tracksChanged.emit()
        state, status = msg.get('state'), msg.get('status')
        if beta_log.enabled() and (
            (state in STATES and STATES[state] != self._playbackState)
            or (status in STATUSES and STATUSES[status] != self._mediaStatus)
        ):
            beta_log.emit('player.state', mode=self.beta_mode, state=state, status=status)
        if msg.get('state') in STATES:
            self._set('playbackState', STATES[msg['state']])
        if msg.get('status') in STATUSES:
            self._set('mediaStatus', STATUSES[msg['status']])

    @Slot()
    def shutdown(self):
        self.stop()
        self.source = QUrl()
