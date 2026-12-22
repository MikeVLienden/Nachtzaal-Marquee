"""Synthetic MKV → real MediaPlayer → VideoOutput + TVPlayer. No real library or HDMI."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QUrl, QObject, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from app.main import Backend

ASS = r"""[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,26,&H00FFFFFF,&H000000FF,&H00000000,&H7F000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:02.30,Default,,0,0,0,,Is {\i1}that {\i0}right?
Dialogue: 0,0:00:02.50,0:00:03.70,Default,,0,0,0,,{\an8\p1}m 0 0 l 10 5 5 6 6 7
Dialogue: 0,0:00:03.80,0:00:04.90,Default,,0,0,0,,{\p1}m 0 0 l 10 5 5 6 6 7{\p0}Dialogue\Nafter
Dialogue: 0,0:00:05.00,0:00:06.40,Default,,0,0,0,,LONG
Dialogue: 0,0:00:07.00,0:00:08.00,Default,,0,0,0,,Again
"""


def wait(predicate, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        QTest.qWait(15)
    raise AssertionError(
        (
            player.position(),
            player.activeSubtitleTrack(),
            hud.property('embeddedCue'),
            caption.property('text'),
            caption.property('visible'),
            changes[-6:],
        )
    )


def capture(label):
    QTest.qWait(65)
    picture = window.grabWindow()
    assert not picture.isNull()
    if os.getenv('MARQUEE_SHOTS_DIR'):
        picture.save(str(Path(os.environ['MARQUEE_SHOTS_DIR']) / ('native-' + label + '.png')))
    # White glyphs over synthetic black. Check both rendered pixels and layout.
    sample = picture.scaledToWidth(320, Qt.SmoothTransformation)
    ys = [y for y in range(sample.height()) if any(sample.pixelColor(x, y).red() > 60 for x in range(sample.width()))]
    print('pixels', label, len(ys), ys[:1], ys[-1:], 'lines', caption.property('lineCount'))
    if label in ('drawing', 'expired', 'off'):
        assert not ys, (label, ys[:5])
    else:
        assert ys and min(ys) > sample.height() * 0.70 and max(ys) < sample.height() * 0.98
        assert 1 <= caption.property('lineCount') <= 3


with tempfile.TemporaryDirectory() as temp:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=temp,
        XDG_CACHE_HOME=temp,
        XDG_DATA_HOME=temp,
        DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
    )
    p = Path(temp)
    (p / 'test.ass').write_text(ASS.replace('LONG', r'\N'.join('Line number: ' + str(n) for n in range(90))))
    (p / 'test.srt').write_text('1\n00:00:01,000 --> 00:00:02,300\n<i>Different</i>\n\n')
    clip = p / 'test.mkv'
    subprocess.run(
        [
            'ffmpeg',
            '-loglevel',
            'error',
            '-f',
            'lavfi',
            '-i',
            'color=black:s=320x180:r=30:d=9',
            '-i',
            str(p / 'test.ass'),
            '-i',
            str(p / 'test.srt'),
            '-map',
            '0:v',
            '-map',
            '1:s',
            '-map',
            '2:s',
            '-c:v',
            'mpeg4',
            '-g',
            '12',
            '-threads',
            '1',
            '-c:s',
            'copy',
            '-metadata:s:s:0',
            'language=eng',
            '-metadata:s:s:1',
            'language=fra',
            str(clip),
        ],
        check=True,
    )
    app = QGuiApplication([])
    backend = Backend()
    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty('hub', backend)
    ctx.setContextProperty('windowed', True)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
    window = engine.rootObjects()[0]
    hud = window.findChild(QObject, 'tvPlayer')
    player = window.findChild(QMediaPlayer, 'mediaEngine')
    caption = window.findChild(QObject, 'externalCaption')
    display = player.videoSink()
    frames, changes, decoded = [], [], []

    def observe(frame):
        if frame.isValid():
            frames.append((frame.startTime(), frame.subtitleText(), frame.size()))

    display.videoFrameChanged.connect(observe)
    backend.embeddedCaption.connect(lambda t: changes.append(t[:50]))
    try:
        streams = [
            {'Type': 'Subtitle', 'Codec': 'ass', 'Language': 'eng'},
            {'Type': 'Subtitle', 'Codec': 'srt', 'Language': 'fra'},
        ]
        backend.trackInfo = backend.trackLabels(streams)
        backend.playReady.emit(QUrl.fromLocalFile(str(clip)).toString(), 'Synthetic', 0)
        wait(lambda: player.activeSubtitleTrack() == 0)
        assert display is not player.videoSink()
        player.videoSink().videoFrameChanged.connect(lambda f: decoded.append(f.startTime()) if f.isValid() else None)
        hud.setProperty('controlsShown', False)
        wait(lambda: caption.property('visible') and caption.property('text') == 'Is <i>that </i>right?')
        capture('italic')
        wait(lambda: player.position() >= 2700 and not caption.property('visible'))
        capture('drawing')
        wait(lambda: caption.property('text') == 'Dialogue<br>after')
        capture('dialogue')
        wait(lambda: 'Line number' in caption.property('text'))
        capture('bounded')
        wait(lambda: player.position() >= 6550 and not caption.property('visible'))
        capture('expired')
        wait(lambda: caption.property('text') == 'Again')
        # After a discontinuity, the old cue must never be shown in place of
        # the new cue, and selecting Off must remove the text immediately.
        player.setPosition(600)
        wait(lambda: caption.property('text') == 'Is <i>that </i>right?')
        player.setActiveSubtitleTrack(-1)
        wait(lambda: not caption.property('visible'))
        capture('off')
        player.setActiveSubtitleTrack(1)
        player.setPosition(550)
        wait(lambda: caption.property('text') == '<i>Different</i>')
        capture('srt')
        player.pause()
        QTest.qWait(140)
        assert frames and not any(t for _, t, _ in frames), changes[:3]
        assert all(size.width() == 320 and size.height() == 180 for _, _, size in frames)
        pts = [ms for ms, _, _ in frames]
        assert decoded and pts[-len(decoded) :] == decoded, (len(pts), len(decoded))
        print(
            'PASS',
            len(decoded),
            'input frame handles forwarded in timestamp order;',
            len(pts),
            'presented frame payloads free of raw tags; ASS/SRT styled pixels, bounds, seek, expiry, Off',
        )
        window.stopPlay()
        assert player.videoSink() is display and not caption.property('visible')
    finally:
        window.stopPlay()
        backend.close()
        engine.deleteLater()
        QTest.qWait(40)
