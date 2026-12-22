"""Opt-in software SDR player prototype. No HDMI modeset, HDR or passthrough."""

import collections
import http.client
import io
import re
import threading
import time
from urllib.parse import urlsplit

import av
from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot, Qt
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtQuick import QQuickImageProvider
from .film_os_player import STATE, STATUS, relay_url
from .subtitle_choice import TEXT_SUBS, caption

S8 = {
    'yuv420p',
    'yuvj420p',
    'yuv422p',
    'yuvj422p',
    'yuv444p',
    'yuvj444p',
    'nv12',
    'rgb24',
    'bgr24',
    'gray',
    'rgba',
    'bgra',
}
MAX_READ = 1024 * 1024


class RangeSource(io.RawIOBase):
    def __init__(self, url, cancel):
        if not relay_url(url):
            raise ValueError('Invalid relay URL')
        u = urlsplit(url)
        self.port, self.path = u.port, u.path
        self.cancel = cancel
        self.where, self.size = 0, 0
        self.cache, self.at = b'', 0
        self._get(0)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.where

    def seek(self, offset, whence=0):
        dest = offset + ({0: 0, 1: self.where, 2: self.size}[whence])
        if dest < 0:
            raise OSError('Negative seek')
        self.where = dest
        return dest

    def _get(self, start):
        if self.cancel.is_set():
            return
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=4)
        try:
            end = start + MAX_READ - 1
            if self.size:
                end = min(end, self.size - 1)
            conn.request('GET', self.path, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'})
            reply = conn.getresponse()
            rg = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', reply.getheader('Content-Range') or '')
            if reply.status != 206 or not rg:
                raise OSError('Original stream does not support seeking')
            lo, hi, total = map(int, rg.groups())
            if lo != start or hi < lo or hi >= total or hi > end or (self.size and self.size != total):
                raise OSError('Invalid media range')
            data = reply.read(hi - lo + 2)
            if len(data) != hi - lo + 1:
                raise OSError('Truncated media range')
            self.cache, self.at, self.size = data, lo, total
        finally:
            conn.close()

    def read(self, n=-1):
        if self.cancel.is_set():
            return b''
        if self.where >= self.size:
            return b''
        if not self.at <= self.where < self.at + len(self.cache):
            try:
                self._get(self.where)
            except (OSError, http.client.HTTPException):
                if not self.cancel.is_set():
                    raise
                return b''
            if self.cancel.is_set():
                return b''
        k = self.where - self.at
        b = self.cache[k : k + min(n if n >= 0 else MAX_READ, MAX_READ)]
        self.where += len(b)
        return b


class SDRFrames(QQuickImageProvider):
    """Supply detached images to Qt Quick without the Multimedia video renderer."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._image = QImage()

    def put(self, image):
        with self._lock:
            self._image = QImage(image)

    def requestImage(self, _id, size, _requested):
        with self._lock:
            image = QImage(self._image)
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


class SDRPlayer(QObject):
    frameUrlChanged = Signal()
    subtitleTextChanged = Signal()
    previewOutputChanged = Signal()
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
    event = Signal(int, str, object)

    def __init__(self, parent=None, *, mute=False, capture_only=False, hdr_preview=False):
        super().__init__(parent)
        self._hdr_preview = bool(hdr_preview)
        self._previewOutput = ''
        self._source = QUrl()
        self._position = self._duration = 0
        self._seekable = False
        self._playbackState = STATE.StoppedState.value
        self._mediaStatus = STATUS.NoMedia.value
        self._activeAudioTrack = -1
        self._tracks = []
        self._activeSubtitleTrack = -1
        self._subStream = -1
        self._subTracks = []
        self._subtitleText = ''
        self._cues = []
        self._frames = SDRFrames()
        self._serial = 0
        self._frameUrl = QUrl()
        self._token = 0
        self._cancel = None
        self._workers = []
        self._mute = mute
        self._capture_only = capture_only
        self._sink = None
        self._device = None
        self._pcm = bytearray()
        self.event.connect(self._receive, Qt.ConnectionType.QueuedConnection)
        self._ticker = QTimer(self, interval=10)
        self._ticker.timeout.connect(self._drain)
        self._queued = threading.BoundedSemaphore(8)

    def _set(self, k, v):
        if getattr(self, '_' + k) != v:
            setattr(self, '_' + k, v)
            getattr(self, k + 'Changed').emit()
            if k == 'activeAudioTrack':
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

    @Property(int, notify=activeAudioTrackChanged)
    def activeAudioTrack(self):
        return self._activeAudioTrack

    @activeAudioTrack.setter
    def activeAudioTrack(self, i):
        if 0 <= i < len(self._tracks) and i != self._activeAudioTrack:
            self._set('activeAudioTrack', i)
            if self._playbackState == STATE.PlayingState.value:
                self._start(self._position)

    @Property(int, notify=activeSubtitleTrackChanged)
    def activeSubtitleTrack(self):
        return self._activeSubtitleTrack

    @activeSubtitleTrack.setter
    def activeSubtitleTrack(self, index):
        if index == -1:
            self.chooseSubtitleStream(-1)
        elif 0 <= index < len(self._subTracks):
            self.chooseSubtitleStream(self._subTracks[index][0])

    @Property(str, notify=subtitleTextChanged)
    def subtitleText(self):
        return self._subtitleText

    @Slot(int)
    def chooseSubtitleStream(self, index):
        if self._subStream == index:
            return
        self._subStream = index
        self._set(
            'activeSubtitleTrack', next((i for i, (ident, _) in enumerate(self._subTracks) if ident == index), -1)
        )
        if self._playbackState == STATE.PlayingState.value:
            self._start(self._position)

    def track_labels(self, k):
        return (
            self._tracks.copy() if k == 'audio' else [title for _, title in self._subTracks] if k == 'subtitle' else []
        )

    @Property(QUrl, notify=sourceChanged)
    def source(self):
        return QUrl(self._source)

    @source.setter
    def source(self, url):
        url = QUrl(url)
        if url == self._source:
            return
        self.stop()
        self._source = url
        self.sourceChanged.emit()
        self._tracks = []
        self._subTracks = []
        self._subStream = -1
        self._set('activeSubtitleTrack', -1)
        self.tracksChanged.emit()
        self._set('position', 0)
        self._set('duration', 0)
        self._set('seekable', False)
        self._set('activeAudioTrack', -1)
        self._set('mediaStatus', STATUS.NoMedia.value if url.isEmpty() else STATUS.LoadingMedia.value)

    @Property(str, notify=previewOutputChanged)
    def previewOutput(self):
        return self._previewOutput

    def installFrameProvider(self, engine):
        engine.addImageProvider('film-os-sdr', self._frames)

    @Property(QUrl, notify=frameUrlChanged)
    def frameUrl(self):
        return QUrl(self._frameUrl)

    def _frame(self, image):
        self._frames.put(image)
        self._serial += 1
        self._frameUrl = QUrl() if image.isNull() else QUrl('image://film-os-sdr/frame/' + str(self._serial))
        self.frameUrlChanged.emit()

    def _halt(self):
        self._token += 1
        if self._cancel:
            self._cancel.set()
        self._ticker.stop()
        self._pcm.clear()
        self._cues = []
        self._set('subtitleText', '')
        if self._sink:
            self._sink.reset()
            self._sink.deleteLater()
        self._sink = self._device = None

    def _start(self, pos):
        self._halt()
        url = self._source.toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if not relay_url(url):
            self.errorOccurred.emit(1, 'Ongeldige lokale mediabron.')
            return
        self._workers = [w for w in self._workers if w.is_alive()]
        if len(self._workers) >= 4:
            self.errorOccurred.emit(1, 'De decoder is nog bezig met een eerdere aanvraag.')
            return
        cancel = threading.Event()
        self._cancel = cancel
        args = (self._token, url, pos, max(0, self._activeAudioTrack), self._subStream, cancel)
        self._set('mediaStatus', STATUS.LoadingMedia.value)
        w = threading.Thread(target=self._decode, args=args, daemon=True)
        self._workers.append(w)
        w.start()

    @Slot()
    def play(self):
        if self._source.isEmpty() or self._playbackState == STATE.PlayingState.value:
            return
        self._start(self._position)

    @Slot()
    def pause(self):
        self._halt()
        self._set('playbackState', STATE.PausedState.value)

    @Slot()
    def stop(self):
        self._halt()
        self._set('playbackState', STATE.StoppedState.value)
        self._frame(QImage())
        self._set('previewOutput', '')

    @Slot()
    def shutdown(self):
        self.source = QUrl()

    @Slot(int)
    def setPosition(self, ms):
        if not self._seekable:
            return
        pos = max(0, min(self._duration - 1, ms))
        self._set('position', pos)
        if self._playbackState == STATE.PlayingState.value:
            self._start(pos)

    def _drain(self):
        if not self._device or not self._pcm:
            return
        n = min(self._sink.bytesFree(), len(self._pcm))
        n -= n % 4
        if n > 0:
            written = self._device.write(bytes(self._pcm[:n]))
            if written > 0:
                del self._pcm[:written]

    @Slot(int, str, object)
    def _receive(self, token, op, arg):
        if op in ('video', 'audio'):
            self._queued.release()
        if token != self._token:
            return
        if op == 'ready':
            duration, tracks, selected, subtitles, sub_selected = arg
            self._subTracks = subtitles
            self._set('activeSubtitleTrack', sub_selected)
            self._set('duration', duration)
            self._set('seekable', duration > 0)
            self._tracks = tracks
            self.tracksChanged.emit()
            self._set('activeAudioTrack', selected)
            self._set('mediaStatus', STATUS.LoadedMedia.value)
            if selected >= 0 and not self._mute and not self._capture_only:
                dev = QMediaDevices.defaultAudioOutput()
                fmt = QAudioFormat()
                fmt.setSampleRate(48000)
                fmt.setChannelCount(2)
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                if not dev.isNull() and dev.isFormatSupported(fmt):
                    self._sink = QAudioSink(dev, fmt, self)
                    self._sink.setBufferSize(19200)
                    self._device = self._sink.start()
                    self._ticker.start()
        elif op == 'preview':
            self._set('previewOutput', arg)
        elif op == 'caption':
            self._cues.append(arg)
            self._cues = self._cues[-96:]
        elif op == 'video':
            pos, image = arg
            self._frame(image)
            self._set('position', pos)
            self._cues = [cue for cue in self._cues if cue[1] > pos]
            self._set('subtitleText', '<br>'.join(text for lo, hi, text in self._cues if lo <= pos < hi)[:2200])
            self._set('playbackState', STATE.PlayingState.value)
        elif op == 'audio':
            if self._device and len(self._pcm) < 38400:
                self._pcm.extend(arg)
                self._drain()
        elif op == 'eof':
            self._halt()
            self._set('playbackState', STATE.StoppedState.value)
            self._set('mediaStatus', STATUS.EndOfMedia.value)
        elif op == 'error':
            self._halt()
            self._set('playbackState', STATE.StoppedState.value)
            self.errorOccurred.emit(1, arg)

    def _decode(self, token, url, start, track, sub_index, cancel):
        def event(k, v=None):
            if cancel.is_set():
                return
            if k in ('video', 'audio'):
                while not self._queued.acquire(timeout=0.1):
                    if cancel.is_set():
                        return
            self.event.emit(token, k, v)

        try:
            with RangeSource(url, cancel) as source:
                header = source.read(16)
                source.seek(0)
                fmt = 'matroska' if header.startswith(b'\x1aE\xdf\xa3') else ('mov' if header[4:8] == b'ftyp' else '')
                if not fmt:
                    event('error', 'De SDR-testspeler ondersteunt alleen MKV en MP4.')
                    return
                with av.open(
                    source,
                    format=fmt,
                    options={'enable_drefs': '0', 'probesize': '4000000', 'analyzeduration': '4000000'},
                ) as c:
                    v = next(iter(c.streams.video), None)
                    if v is None or v.codec_context.width > 4096 or v.codec_context.height > 2304:
                        event('error', 'Geen ondersteund videospoor voor deze SDR-test.')
                        return
                    aud = list(c.streams.audio)[:64]
                    index = min(track, len(aud) - 1)
                    a = aud[index] if aud else None
                    labels = [
                        str(st.metadata.get('title') or st.metadata.get('language') or 'Audio ' + str(i + 1))[:80]
                        for i, st in enumerate(aud)
                    ]
                    ss = [st for st in c.streams.subtitles if st.codec_context.name in TEXT_SUBS][:192]
                    sub_labels = [
                        (
                            st.index,
                            str(st.metadata.get('title') or st.metadata.get('language') or 'Ondertitels ' + str(i + 1))[
                                :80
                            ],
                        )
                        for i, st in enumerate(ss)
                    ]
                    sub_selected = next((i for i, st in enumerate(ss) if st.index == sub_index), -1)
                    sub = ss[sub_selected] if sub_selected >= 0 else None
                    if sub_index >= 0 and sub is None:
                        event('error', 'Het geselecteerde tekstspoor is niet beschikbaar in dit bestand.')
                        return
                    resample = (
                        av.AudioResampler(format='s16', layout='stereo', rate=48000) if a and not self._mute else None
                    )
                    origin = (c.start_time or 0) / 1_000_000
                    skip = start / 1000
                    if start:
                        c.seek(int((origin + skip) * 1_000_000), backward=True)
                    duration = max(0, min(2147483647, int((c.duration or 0) / 1000)))
                    clock = None
                    vid = False
                    meta = False
                    output = ''
                    if self._hdr_preview:
                        from .film_os_pq_preview import pq_base, preview_image
                    for packet in c.demux(*[st for st in (v, a, sub) if st is not None]):
                        if cancel.is_set():
                            return
                        if sub is not None and packet.stream.index == sub.index:
                            if packet.pts is None or packet.time_base is None:
                                continue
                            stamp = float(packet.pts * packet.time_base) - origin
                            length = float(packet.duration * packet.time_base) if packet.duration else 3.0
                            if stamp + length > skip:
                                for line in packet.decode():
                                    text = caption(line)
                                    if text:
                                        event(
                                            'caption',
                                            (max(0, int(stamp * 1000)), int((stamp + min(length, 60)) * 1000), text),
                                        )
                            continue
                        for f in packet.decode():
                            if f.time is None:
                                continue
                            stamp = float(f.time) - origin
                            if stamp < skip - 0.035:
                                continue
                            video = packet.stream.index == v.index
                            if video:
                                marked = any(
                                    'DOVI' in item.name or 'HDR' in item.name or 'MASTERING_DISPLAY' in item.name
                                    for item in f.side_data
                                )
                                as_pq = self._hdr_preview and pq_base(f)
                                if not as_pq and (f.format.name not in S8 or int(f.color_trc) in (16, 18) or marked):
                                    event(
                                        'error',
                                        'Geen passende SDR- of HDR10-basislaag. Dolby Vision zonder HDR10-basislaag werkt niet in deze test.',
                                    )
                                    return
                                new_output = (
                                    'HDR10-basislaag → SDR'
                                    if as_pq
                                    else ('SDR-bron → SDR' if self._hdr_preview else '')
                                )
                                if new_output != output:
                                    event('preview', new_output)
                                    output = new_output
                                if not meta:
                                    event('ready', (duration, labels, index, sub_labels, sub_selected))
                                    meta = True
                            if not meta:
                                continue
                            if clock is None:
                                clock = time.monotonic() - stamp
                            delay = clock + stamp - time.monotonic() - (0 if video else 0.06)
                            if delay > 0 and cancel.wait(min(delay, 2)):
                                return
                            if video:
                                if as_pq:
                                    image = preview_image(f)
                                else:
                                    if f.width * f.height > 1280 * 720:
                                        scale = min(1280 / f.width, 720 / f.height)
                                        width = max(2, int(f.width * scale) // 2 * 2)
                                        height = max(2, int(f.height * scale) // 2 * 2)
                                    else:
                                        width, height = f.width, f.height
                                    f = f.reformat(width=width, height=height, format='rgb24')
                                    p = f.planes[0]
                                    image = QImage(
                                        bytes(p), f.width, f.height, p.line_size, QImage.Format.Format_RGB888
                                    ).copy()
                                event('video', (max(start, int(stamp * 1000)), image))
                                vid = True
                            elif resample:
                                for pcm in resample.resample(f):
                                    event('audio', bytes(pcm.planes[0])[: pcm.samples * 4])
                    if vid:
                        if not cancel.wait(0.15):
                            event('eof')
                    else:
                        event('error', 'Uit deze bron kon geen SDR-beeld worden gedecodeerd.')
        except Exception as exc:
            if not cancel.is_set():
                # Do not log the relay capability URL or remote metadata.
                event(
                    'error',
                    'De SDR-testspeler kon het origineel niet openen of decoderen (' + type(exc).__name__ + ').',
                )
