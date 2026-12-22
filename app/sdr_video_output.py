"""A narrow P010 presentation fallback for explicitly SDR, untagged HD HEVC.

Hardware decode, 10-bit samples, subtitles and the existing HDMI lease stay
intact. This only re-packs the affected two-plane decoder output into the
three-plane layout the Qt software-decoded path uses on the same display.
"""

import ctypes as C
import functools
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QLibraryInfo, Signal, Slot
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink
from .refresh_rate import stream_rate
from .subtitles import styled_caption

Pixel = QVideoFrameFormat.PixelFormat
Color = QVideoFrameFormat.ColorSpace
Transfer = QVideoFrameFormat.ColorTransfer
Range = QVideoFrameFormat.ColorRange


def prefers_planar_sdr(choice):
    """Match the observed class; never guess that an unknown source is SDR."""
    video = choice.video
    if not 0 < stream_rate(choice.streams, False) <= 30:
        return False  # no unmeasured high-rate or explicitly variable-rate processing
    if not (
        choice.provider == 'jellyfin'
        and video.hdr == 'SDR'
        and not video.dv_only
        and video.codec in {'hevc', 'h265', 'hvc1', 'hev1'}
        and video.depth == 10
        and 0 < video.width <= 1920
        and 0 < video.height <= 1080
    ):
        return False
    stream = next(
        (
            s
            for s in choice.streams
            if s.get('Type') == 'Video' and not s.get('IsAttachedPic') and not s.get('IsExternal')
        ),
        {},
    )
    missing = {'', 'unknown', 'unspecified', 'n/a', 'reserved'}
    return (
        str(stream.get('VideoRangeType') or '').strip().lower() == 'sdr'
        and not stream.get('IsDolbyVision')
        and not stream.get('DvProfile')
        and all(
            str(stream.get(k) or '').strip().lower() in missing
            for k in ('ColorSpace', 'ColorPrimaries', 'ColorTransfer')
        )
    )


def _affected_frame(frame):
    fmt = frame.surfaceFormat()
    return (
        frame.isValid()
        and fmt.pixelFormat() == Pixel.Format_P010
        and 0 < fmt.frameWidth() <= 1920
        and 0 < fmt.frameHeight() <= 1080
        and not (fmt.frameWidth() % 2 or fmt.frameHeight() % 2)
        and fmt.colorSpace() == Color.ColorSpace_Undefined
        and fmt.colorTransfer() == Transfer.ColorTransfer_Unknown
        and fmt.colorRange() == Range.ColorRange_Video
    )


@functools.lru_cache(maxsize=1)
def _load_scaler():
    if not sys.platform.startswith('linux') or sys.byteorder != 'little':
        return None
    # Use the same libraries as the pinned Qt wheel, not arbitrary system
    # FFmpeg versions or environment-selected paths. A missing wheel library
    # leaves the ordinary playback route intact.
    lib = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.LibrariesPath))
    try:
        # Resolve pixel names through swscale's own avutil dependency. Qt
        # has already initialized its multimedia backend by this point.
        sw = C.CDLL(str(lib / 'libswscale.so'))
        fmt = sw.av_get_pix_fmt
        fmt.argtypes = [C.c_char_p]
        fmt.restype = C.c_int
        src, dst = (fmt(n) for n in (b'p010le', b'yuv420p10le'))
        if min(src, dst) < 0:
            return None
        sw.sws_getContext.argtypes = [C.c_int] * 7 + [C.c_void_p] * 3
        sw.sws_getContext.restype = C.c_void_p
        sw.sws_freeContext.argtypes = [C.c_void_p]
        sw.sws_freeContext.restype = None
        sw.sws_scale.argtypes = [
            C.c_void_p,
            C.POINTER(C.c_void_p),
            C.POINTER(C.c_int),
            C.c_int,
            C.c_int,
            C.POINTER(C.c_void_p),
            C.POINTER(C.c_int),
        ]
        sw.sws_scale.restype = C.c_int
        return sw, src, dst
    except (OSError, AttributeError):
        return None


def _planes(frame, widths, heights):
    if frame.planeCount() != len(widths):
        raise ValueError('unexpected number of video planes')
    pointers, strides, owners = (C.c_void_p * 4)(), (C.c_int * 4)(), []
    for i, (row_bytes, rows) in enumerate(zip(widths, heights)):
        stride = frame.bytesPerLine(i)
        data = frame.bits(i)
        if stride < row_bytes or data is None or min(len(data), frame.mappedBytes(i)) < stride * rows:
            raise ValueError('invalid video plane')
        # Keep the exported buffer objects alive until sws_scale has returned.
        owners.append(C.c_uint8.from_buffer(data))
        pointers[i] = C.addressof(owners[-1])
        strides[i] = stride
    return pointers, strides, owners


class PlanarConverter:
    """Bit-exact unscaled P010-to-planar repack; no YUV/RGB colour conversion."""

    def __init__(self):
        self.api = _load_scaler()
        self.ctx = None
        self.extent = None

    def close(self):
        if self.ctx:
            self.api[0].sws_freeContext(self.ctx)
            self.ctx = None
        self.extent = None

    def __del__(self):
        self.close()

    def convert(self, source):
        if not self.api or not _affected_frame(source):
            return source
        a = source.surfaceFormat()
        w, h = a.frameWidth(), a.frameHeight()
        sw, src, dst = self.api
        if self.extent != (w, h):
            self.close()
            # SWS_POINT | SWS_BITEXACT, same dimensions and bit depth.
            self.ctx = sw.sws_getContext(w, h, src, w, h, dst, 0x10 | 0x80000, None, None, None)
            self.extent = (w, h) if self.ctx else None
        if not self.ctx:
            return source

        b = QVideoFrameFormat(a.frameSize(), Pixel.Format_YUV420P10)
        b.setViewport(a.viewport())
        b.setColorSpace(a.colorSpace())
        b.setColorTransfer(a.colorTransfer())
        b.setColorRange(a.colorRange())
        b.setFrameRate(a.frameRate())
        b.setRotation(a.rotation())
        b.setMirrored(a.isMirrored())
        b.setScanLineDirection(a.scanLineDirection())
        b.setMaxLuminance(a.maxLuminance())
        destination = QVideoFrame(b)
        if not source.map(QVideoFrame.MapMode.ReadOnly):
            return source
        try:
            if not destination.map(QVideoFrame.MapMode.WriteOnly):
                return source
            try:
                ip, il, keep_in = _planes(source, (2 * w, 2 * w), (h, h // 2))
                op, ol, keep_out = _planes(destination, (2 * w, w, w), (h, h // 2, h // 2))
                if sw.sws_scale(self.ctx, ip, il, 0, h, op, ol) != h:
                    return source
            finally:
                destination.unmap()
        except (ValueError, TypeError, BufferError):
            return source
        finally:
            source.unmap()

        destination.setStartTime(source.startTime())
        destination.setEndTime(source.endTime())
        destination.setRotation(source.rotation())
        destination.setMirrored(source.mirrored())
        destination.setSubtitleText(source.subtitleText())
        return destination


class PlanarOutput(QObject):
    """Present a decoded frame only once and keep raw text out of VideoOutput.

    FFmpeg updates subtitleText independently of videoFrameChanged. Replacing
    strings directly on that sink is racy: the frame can already have copied
    the raw ASS before our Python slot runs. With a caption overlay, the real
    VideoOutput sink stays caption-free; setVideoFrame stamps its own empty
    subtitle onto the shared handle, including on the hardware/texture path.
    """

    caption = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._converter = None
        self._input = None
        self._output = None
        self._logged = False

    def route(self, requested, display, direct, *, overlay=False):
        last_input, last_output = self._input, self._output
        self._input = self._output = None  # drop queued frames from the old player
        if last_input is not None:
            last_input.videoFrameChanged.disconnect(self._frame)
            last_input.subtitleTextChanged.disconnect(self._subtitle)
            last_input.deleteLater()
        if last_output is not None:
            last_output.setSubtitleText('')
            last_output.setVideoFrame(QVideoFrame())
        if self._converter is not None:
            self._converter.close()
        self._overlay = overlay
        self._planar = False
        self.caption.emit('')
        if not isinstance(display, QVideoSink):
            return direct
        if requested:
            if self._converter is None:
                self._converter = PlanarConverter()
            self._planar = bool(self._converter.api)
        if not self._planar and not overlay:
            return direct
        self._output = display
        self._input = QVideoSink(self)
        if overlay:
            display.setSubtitleText('')
            # Preserve the decoder's texture interop; never map an ordinary
            # frame or change colour metadata just to render captions.
            if not self._planar and display.rhi() is not None:
                self._input.setRhi(display.rhi())
        self._logged = False
        self._input.videoFrameChanged.connect(self._frame)
        self._input.subtitleTextChanged.connect(self._subtitle)
        return self._input

    @Slot(QVideoFrame)
    def _frame(self, frame):
        if self._input is None or self.sender() != self._input:
            return
        converted = self._converter.convert(frame) if self._planar else frame
        self._output.setVideoFrame(converted)
        if converted is not frame and not self._logged:
            self._logged = True
            print('MarqueeVideo untagged-sdr-p010-planar', flush=True)

    @Slot(str)
    def _subtitle(self, text):
        if self._input is not None and self.sender() == self._input:
            if self._overlay:
                # A superseded event after a seek or track change is obsolete.
                if text == self._input.subtitleText():
                    self.caption.emit(styled_caption(text))
            else:
                self._output.setSubtitleText(text)
