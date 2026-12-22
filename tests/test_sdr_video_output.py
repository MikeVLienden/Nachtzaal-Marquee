"""Pixel-accurate guardrails for Beelink's untagged SDR presentation route."""

import struct
import unittest
from types import SimpleNamespace
import importlib.util
import os

if importlib.util.find_spec('PySide6'):
    from PySide6.QtCore import QSize, QRect
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame, QVideoFrameFormat, QVideoSink
    from app.sdr_video_output import (
        PlanarConverter,
        PlanarOutput,
        _load_scaler,
        prefers_planar_sdr,
    )


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'PySide6 required')
class SdrVideoOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.backend_init = QMediaPlayer()

    def test_only_confirmed_untagged_hd_hevc10_sdr(self):
        def suggests(provider='jellyfin', video=None, **extra):
            tags = dict(Type='Video', VideoRangeType='SDR', AverageFrameRate=24000 / 1001)
            tags.update(extra)
            v = dict(width=1920, height=960, hdr='SDR', codec='hevc', depth=10, dv_only=False)
            v.update(video or {})
            return prefers_planar_sdr(
                SimpleNamespace(
                    provider=provider,
                    video=SimpleNamespace(**v),
                    streams=({'Type': 'Video', 'IsAttachedPic': True}, tags),
                )
            )

        self.assertTrue(suggests(ColorSpace='unknown'))
        for kwargs in (
            {'provider': 'plex'},
            {'video': {'width': 3840, 'height': 2160}},
            {'video': {'hdr': 'HDR10'}},
            {'video': {'depth': 8}},
            {'video': {'codec': 'h264'}},
            {'ColorPrimaries': 'bt2020'},
            {'ColorSpace': 'bt709'},
            {'ColorTransfer': 'smpte2084'},
            {'ColorTransfer': 'arib-std-b67'},
            {'DvProfile': 5},
            {'IsDolbyVision': True},
            {'AverageFrameRate': 60},
            {'AverageFrameRate': None},
            {'FrameRateMode': 'VFR'},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertFalse(suggests(**kwargs))
        default_video = SimpleNamespace(
            provider='jellyfin',
            streams=({'Type': 'Video'},),
            video=SimpleNamespace(width=1920, height=960, hdr='', codec='hevc', depth=10, dv_only=False),
        )
        self.assertFalse(prefers_planar_sdr(default_video))

    def test_native_repack_keeps_all_ten_bits_and_frame_metadata(self):
        if not _load_scaler():
            self.skipTest('Bundled Linux FFmpeg scaler required')
        p = QVideoFrameFormat.PixelFormat
        color = QVideoFrameFormat.ColorRange
        w, h = 96, 50
        fmt = QVideoFrameFormat(QSize(w, h), p.Format_P010)
        fmt.setColorRange(color.ColorRange_Video)
        fmt.setViewport(QRect(2, 2, w - 4, h - 4))
        fmt.setFrameRate(24000 / 1001)
        source = QVideoFrame(fmt)
        source.setStartTime(8641000)
        source.setEndTime(8683000)
        source.setSubtitleText('English: keep this cue')
        source.setMirrored(True)
        self.assertTrue(source.map(QVideoFrame.MapMode.WriteOnly))
        try:
            for y in range(h):
                luma = source.bits(0)
                pitch = source.bytesPerLine(0)
                for x in range(w):
                    struct.pack_into('<H', luma, pitch * y + 2 * x, ((19 * y + 13 * x) % 1024) << 6)
            for y in range(h // 2):
                uv = source.bits(1)
                pitch = source.bytesPerLine(1)
                for x in range(w // 2):
                    struct.pack_into(
                        '<HH',
                        uv,
                        pitch * y + 4 * x,
                        ((31 * y + 23 * x + 8) % 1024) << 6,
                        ((27 * y + 11 * x + 19) % 1024) << 6,
                    )
        finally:
            source.unmap()

        converter = PlanarConverter()
        self.addCleanup(converter.close)
        output = converter.convert(source)
        self.assertNotEqual(source.pixelFormat(), output.pixelFormat())
        self.assertEqual(p.Format_YUV420P10, output.pixelFormat())
        f = output.surfaceFormat()
        self.assertEqual(f.viewport(), fmt.viewport())
        self.assertEqual(f.frameRate(), fmt.frameRate())
        self.assertEqual(f.colorRange(), color.ColorRange_Video)
        self.assertEqual(output.startTime(), 8641000)
        self.assertEqual(output.endTime(), 8683000)
        self.assertEqual(output.subtitleText(), 'English: keep this cue')
        self.assertTrue(output.mirrored())
        self.assertTrue(output.map(QVideoFrame.MapMode.ReadOnly))
        try:
            formulas = ((w, h, 19, 13, 0), (w // 2, h // 2, 31, 23, 8), (w // 2, h // 2, 27, 11, 19))
            for i, (width, height, yf, xf, off) in enumerate(formulas):
                stride = output.bytesPerLine(i)
                for y in range(height):
                    row = struct.unpack_from(f'<{width}H', output.bits(i), stride * y)
                    self.assertEqual(row, tuple((yf * y + xf * x + off) % 1024 for x in range(width)))
        finally:
            output.unmap()

    def test_hdr_and_other_formats_go_through_unmodified(self):
        p = QVideoFrameFormat.PixelFormat
        c = QVideoFrameFormat.ColorSpace
        t = QVideoFrameFormat.ColorTransfer
        v = QVideoFrameFormat.ColorRange.ColorRange_Video
        patch = PlanarConverter()
        self.addCleanup(patch.close)
        candidates = [
            (QSize(3840, 2160), p.Format_P010, c.ColorSpace_BT2020, t.ColorTransfer_ST2084),
            (QSize(1920, 1080), p.Format_P010, c.ColorSpace_BT2020, t.ColorTransfer_ST2084),
            (QSize(1920, 1080), p.Format_P010, c.ColorSpace_BT709, t.ColorTransfer_BT709),
            (QSize(1920, 1080), p.Format_YUV420P10, c.ColorSpace_Undefined, t.ColorTransfer_Unknown),
        ]
        for size, pixel, color, transfer in candidates:
            a = QVideoFrameFormat(size, pixel)
            a.setColorSpace(color)
            a.setColorTransfer(transfer)
            a.setColorRange(v)
            frame = QVideoFrame(a)
            self.assertIs(patch.convert(frame), frame)

    def test_sink_lifecycle_and_subtitles_do_not_cross_episodes(self):
        if not _load_scaler():
            self.skipTest('Bundled Linux FFmpeg scaler required')
        target = QVideoSink()
        filt = PlanarOutput()
        self.assertIs(filt.route(False, target, target), target)
        tap = filt.route(True, target, target)
        self.assertIsNot(tap, target)
        player = QMediaPlayer()
        player.setVideoOutput(tap)
        self.assertIs(player.videoSink(), tap)
        tap.setSubtitleText('normal subtitle')
        self.assertEqual(target.subtitleText(), 'normal subtitle')
        fmt = QVideoFrameFormat(QSize(96, 50), QVideoFrameFormat.PixelFormat.Format_YUV420P10)
        tap.setVideoFrame(QVideoFrame(fmt))
        self.assertTrue(target.videoFrame().isValid())
        self.assertIs(filt.route(False, target, target), target)
        player.setVideoOutput(target)
        self.assertIs(player.videoSink(), target)
        self.assertFalse(target.videoFrame().isValid())
        self.assertEqual(target.subtitleText(), '')
        tap.setSubtitleText('stale cue')
        self.assertEqual(target.subtitleText(), '')
        tap = filt.route(True, target, target)
        tap.setVideoFrame(QVideoFrame(fmt))
        self.assertTrue(target.videoFrame().isValid())
        tap.setVideoFrame(QVideoFrame())
        self.assertFalse(target.videoFrame().isValid())
        filt.route(False, target, target)

    def test_caption_bridge_preserves_4k_hdr_handles_and_switches(self):
        target = QVideoSink()
        filt = PlanarOutput()
        captions = []
        filt.caption.connect(captions.append)
        source = filt.route(False, target, target, overlay=True)
        self.assertIsNot(source, target)
        source.setSubtitleText(r'Is {\i1}that{\i0} so?')
        self.assertEqual(captions, ['', 'Is <i>that</i> so?'])
        fmt = QVideoFrameFormat(QSize(3840, 2160), QVideoFrameFormat.PixelFormat.Format_P010)
        fmt.setColorSpace(QVideoFrameFormat.ColorSpace.ColorSpace_BT2020)
        fmt.setColorTransfer(QVideoFrameFormat.ColorTransfer.ColorTransfer_ST2084)
        fmt.setFrameRate(60000 / 1001)
        ring = [QVideoFrame(fmt), QVideoFrame(fmt)]
        for i in range(120):
            frame = ring[i % 2]
            frame.setStartTime(i * 16683)
            source.setVideoFrame(frame)
            presented = target.videoFrame()
            self.assertEqual(frame, presented)  # exactly the same QVideoFrame buffer handle
            self.assertEqual(presented.startTime(), i * 16683)
            self.assertEqual(presented.surfaceFormat().frameRate(), fmt.frameRate())
            self.assertEqual(presented.surfaceFormat().colorTransfer(), fmt.colorTransfer())
            self.assertEqual(presented.surfaceFormat().colorSpace(), fmt.colorSpace())
            self.assertEqual(presented.subtitleText(), '')
        self.assertEqual(len(captions), 2)  # no reprocessing on video frames
        source.setSubtitleText(r'{\p1}m 0 0 l 1 1')
        self.assertEqual(captions[-1], '')
        source.setSubtitleText('Next')
        self.assertEqual(captions[-1], 'Next')
        source.setSubtitleText('')
        self.assertEqual(captions[-1], '')
        source.setSubtitleText('Before switch')
        new = filt.route(False, target, target, overlay=True)
        source.setSubtitleText('Stale')
        self.assertEqual(captions[-1], '')
        new.setSubtitleText('New episode')
        self.assertEqual(captions[-1], 'New episode')
        self.assertIs(filt.route(False, target, target), target)
        self.assertEqual(captions[-1], '')

    def test_caption_bridge_still_repackages_untagged_sdr(self):
        if not _load_scaler():
            self.skipTest('Bundled Linux FFmpeg scaler required')
        target = QVideoSink()
        filt = PlanarOutput()
        captions = []
        filt.caption.connect(captions.append)
        source = filt.route(True, target, target, overlay=True)
        fmt = QVideoFrameFormat(QSize(96, 50), QVideoFrameFormat.PixelFormat.Format_P010)
        fmt.setColorRange(QVideoFrameFormat.ColorRange.ColorRange_Video)
        frame = QVideoFrame(fmt)
        frame.setStartTime(101000)
        source.setSubtitleText(r'{\pos(20,30)}Dialogue')
        source.setVideoFrame(frame)
        self.assertEqual(captions[-1], 'Dialogue')
        self.assertEqual(target.videoFrame().subtitleText(), '')
        self.assertEqual(target.videoFrame().startTime(), 101000)
        self.assertEqual(target.videoFrame().pixelFormat(), QVideoFrameFormat.PixelFormat.Format_YUV420P10)
        filt.route(False, target, target)
