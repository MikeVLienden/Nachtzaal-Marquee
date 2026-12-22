"""Private synthetic end-to-end: native Home → title → player by remote, actual decoded
frames & range traffic, seek, embedded audio/subs, sidecar English, Back and progress.
Set MARQUEE_SHOTS_DIR to keep optional PNGs of the synthetic film, not a real account.
"""

import array, json, math, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QUrl, QObject, QPoint, QPointF
from PySide6.QtGui import QGuiApplication, QWindow, QColor, QImage, QPainter, QLinearGradient, QPen, QPolygonF
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtMultimedia import QMediaPlayer, QAudioBufferOutput, QAudioFormat, QMediaDevices
from app.core import config_path, save_session
from app.main import Backend

temp = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM='offscreen',
    QT_QUICK_BACKEND='software',
    XDG_CONFIG_HOME=temp.name,
    XDG_CACHE_HOME=temp.name + '/cache',
)
folder = Path(temp.name)
app = QGuiApplication([])
screenshots = os.getenv('MARQUEE_SHOTS_DIR')


def test_frame(path):
    img = QImage(640, 360, QImage.Format.Format_RGB32)
    p = QPainter(img)
    sky = QLinearGradient(0, 0, 0, 360)
    sky.setColorAt(0, QColor('#172e4f'))
    sky.setColorAt(0.65, QColor('#e1a389'))
    sky.setColorAt(1, QColor('#7c6989'))
    p.fillRect(img.rect(), sky)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#f6c898'))
    p.drawEllipse(QPointF(420, 191), 37, 37)
    for j, (y, color) in enumerate([(233, '#7c7188'), (254, '#514f70'), (275, '#333b58'), (328, '#182a3b')]):
        pts = [
            QPointF(x, y + 21 * math.sin(x / (39 + j * 11) + j) + 12 * math.cos(x / (24 + j * 9) + j * 0.66))
            for x in range(-10, 660, 5)
        ]
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF(pts + [QPointF(660, 361), QPointF(-10, 361)]))
    p.end()
    assert img.save(str(path))


test_frame(folder / 'night.png')
(folder / 'embedded.srt').write_text('1\n00:00:00,000 --> 00:01:14,900\nText track from the video.\n\n')
f = folder / 'test.mkv'
subprocess.run(
    [
        'ffmpeg',
        '-hide_banner',
        '-loglevel',
        'error',
        '-loop',
        '1',
        '-framerate',
        '8',
        '-i',
        str(folder / 'night.png'),
        '-f',
        'lavfi',
        '-i',
        'sine=frequency=440:sample_rate=16000',
        '-f',
        'lavfi',
        '-i',
        'sine=frequency=880:sample_rate=16000',
        '-i',
        str(folder / 'embedded.srt'),
        '-map',
        '0:v',
        '-map',
        '1:a',
        '-map',
        '2:a',
        '-map',
        '3:s',
        '-t',
        '75',
        '-threads',
        '2',
        '-c:v',
        'mpeg4',
        '-g',
        '12',
        '-q:v',
        '5',
        '-c:a',
        'aac',
        '-b:a',
        '28k',
        '-c:s',
        'srt',
        '-metadata:s:a:0',
        'language=jpn',
        '-metadata:s:a:0',
        'title=Original',
        '-metadata:s:a:1',
        'language=eng',
        '-metadata:s:a:1',
        'title=Second audio',
        '-metadata:s:s:0',
        'language=fra',
        '-metadata:s:s:0',
        'title=Français complet',
        str(f),
    ],
    check=True,
)
media = f.read_bytes()
events = []
transfers = []
headers = []
item = dict(
    Id='1',
    Type='Movie',
    Name='Nachtrit',
    ProductionYear=2027,
    RunTimeTicks=750_000_000,
    UserData={'PlaybackPositionTicks': 12_000_000},
)
external = [
    'English • Full dialogue',
    'Nederlands',
    'Deutsch',
    'Español',
    'Polski',
    'Italiano',
    'Português',
    'Suomi',
    '日本語',
]
streams = [
    {'Type': 'Audio', 'Index': 1, 'Language': 'jpn', 'DisplayTitle': 'Japans · Original'},
    {'Type': 'Audio', 'Index': 2, 'Language': 'eng', 'DisplayTitle': 'Engels · Second audio'},
    {'Type': 'Subtitle', 'Index': 3, 'Language': 'fra', 'DisplayTitle': 'Français complet'},
] + [
    {'Type': 'Subtitle', 'IsExternal': True, 'DisplayTitle': label, 'Index': i + 4} for i, label in enumerate(external)
]


class H(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def output(self, v, ct='application/json', code=200):
        if not isinstance(v, bytes):
            v = json.dumps(v).encode()
        self.send_response(code)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', str(len(v)))
        self.end_headers()
        try:
            self.wfile.write(v)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        headers.append(self.headers.get('Authorization', ''))
        if path == '/Videos/1/stream':
            a = 0
            b = len(media) - 1
            r = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
            transfers.append((a, b) if not r else (int(r[1]), r[2]))
            if r:
                a = int(r[1])
                b = min(int(r[2]) if r[2] else b, b)
            if a > b:
                self.send_error(416)
                return
            self.send_response(206 if r else 200)
            if r:
                self.send_header('Content-Range', f'bytes {a}-{b}/{len(media)}')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(b - a + 1))
            self.send_header('Content-Type', 'video/x-matroska')
            self.end_headers()
            try:
                self.wfile.write(media[a : b + 1])
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if path.endswith('/Stream.vtt'):
            self.output(b'WEBVTT\n\n00:00:00.010 --> 00:01:14.890\nFollow the last light home.\n', 'text/vtt')
            return
        if '/Images/' in path:
            self.output((folder / 'night.png').read_bytes(), 'image/png')
            return
        if path == '/Items/1':
            self.output(item)
            return
        if path == '/Items':
            self.output({'Items': [item], 'TotalRecordCount': 1})
            return
        if path == '/UserItems/Resume':
            self.output({'Items': []})
            return
        self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if path == '/Items/1/PlaybackInfo':
            self.output(
                {'PlaySessionId': 'session', 'MediaSources': [{'Id': '1', 'Protocol': 'File', 'MediaStreams': streams}]}
            )
            return
        if path.startswith('/Sessions/Playing'):
            events.append((path, data))
            self.output({})
            return
        self.send_error(404)


h = ThreadingHTTPServer(('127.0.0.1', 0), H)
threading.Thread(target=h.serve_forever, daemon=True).start()
save_session(config_path(), {'server': 'http://127.0.0.1:' + str(h.server_port), 'uid': 'test', 'token': 'dummy'})
b = Backend()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty('hub', b)
engine.rootContext().setContextProperty('windowed', True)
qml = Path(__file__).resolve().parents[1] / 'app/qml/Main.qml'
engine.load(QUrl.fromLocalFile(str(qml)))
assert engine.rootObjects()
w = engine.rootObjects()[0]
player = w.findChild(QMediaPlayer, 'mediaEngine')
hud = w.findChild(QObject, 'tvPlayer')
assert hud, 'TVPlayer integration missing'
frames = []
player.videoSink().videoFrameChanged.connect(lambda f: frames.append(True) if f.isValid() else None)
embedded_cues = []
player.videoSink().subtitleTextChanged.connect(lambda s: embedded_cues.append(s))
# In CI there may be no physical sound device: distinguish decoded audio
# evidence from a claim that a real HDMI loudspeaker made sound.
fmt = QAudioFormat()
fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
fmt.setSampleRate(16000)
fmt.setChannelCount(1)
pcm = QAudioBufferOutput(fmt)
nonzero = []


def sample(buf):
    if buf.isValid() and not nonzero:
        data = bytes(buf.constData())
        samples = array.array('h')
        samples.frombytes(data)
        if any(abs(x) > 32 for x in samples):
            nonzero.append(max(samples))


pcm.audioBufferReceived.connect(sample)
player.setAudioBufferOutput(pcm)
K = Qt.Key
left = K.Key_Left
right = K.Key_Right
up = K.Key_Up
down = K.Key_Down
ok = K.Key_Return
back = K.Key_Escape


def key(k):
    QTest.keyClick(w, k)
    app.processEvents()


def prop(obj, k):
    v = obj.property(k)
    return v.toVariant() if hasattr(v, 'toVariant') else v


def poll(test, sec=6):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        if test():
            return
        QTest.qWait(20)
    assert test(), (
        w.property('mode'),
        w.property('message'),
        w.property('playback'),
        player.position(),
        hud.property('sheet'),
        hud.property('region'),
        events[-2:],
    )


def shot(name):
    if not screenshots:
        return
    q = Path(screenshots)
    q.mkdir(parents=True, exist_ok=True)
    for x, y in [(1920, 1080), (3840, 2160)]:
        w.resize(x, y)
        QTest.qWait(120)
        im = w.grabWindow()
        assert not im.isNull() and im.width() == x and im.height() == y
        assert sum(im.pixelColor(x // 3, y // 3).getRgb()[:3]) > 30, 'Decoded picture is black'
        assert im.save(str(q / f'{name}-{y}p.png'))
    w.resize(1280, 720)
    QTest.qWait(80)


def visible_summary(expected):
    # Repeater children are visual children, not necessarily QObject children.
    def visual(item):
        if item.objectName() == 'playAction2':
            return item
        for child in item.childItems():
            match = visual(child)
            if match is not None:
                return match

    action = visual(w.contentItem())
    assert action is not None, 'Subtitle control is missing'
    assert prop(hud, 'currentSubtitle') == expected and prop(action, 'summary') == expected, (
        expected,
        prop(hud, 'currentSubtitle'),
        prop(action, 'summary'),
        player.activeSubtitleTrack(),
        prop(hud, 'externalIndex'),
    )


def launch():
    # Real catalogue + remote flow, no backend.preparePlay shortcut.
    poll(lambda: not w.property('busy') and bool(prop(w, 'shelves')))
    if w.property('zone') == 'header':
        key(right)
    key(ok)
    poll(lambda: w.property('mode') == 'detail')
    key(ok)
    poll(lambda: w.property('started') and len(frames) > 0 and player.position() >= 1200)


try:
    assert b.subtitlePolicy == 'english'
    launch()
    poll(lambda: hud.property('defaultApplied') and hud.property('externalIndex') == 0 and bool(nonzero))
    visible_summary(external[0])
    assert player.activeAudioTrack() >= 0 and not player.audioOutput().isMuted() and player.audioOutput().volume() > 0
    assert player.audioOutput().device().id() == QMediaDevices.defaultAudioOutput().id()
    poll(lambda: len(events) > 0)
    assert events[0][0] == '/Sessions/Playing'
    assert b.receiver.IsPlaying()
    assert len(player.audioTracks()) == 2 and len(player.subtitleTracks()) == 1 and b.extraTracks() == external
    w.setVisibility(QWindow.Visibility.Minimized)
    poll(lambda: player.playbackState() == QMediaPlayer.PausedState)
    background_pos = player.position()
    poll(lambda: any(path.endswith('/Progress') and payload.get('IsPaused') is True for path, payload in events))
    w.setVisibility(QWindow.Visibility.Windowed)
    w.requestActivate()
    QTest.qWait(550)
    assert player.playbackState() == QMediaPlayer.PausedState and abs(background_pos - player.position()) < 250
    poll(lambda: w.property('mayPlayVideo'))
    key(K.Key_Space)
    poll(lambda: player.playbackState() == QMediaPlayer.PlayingState)
    print('PASS native minimize pauses and keeps the position; foreground does not resume automatically.', flush=True)
    key(K.Key_Space)
    poll(lambda: player.playbackState() == QMediaPlayer.PausedState)
    # Timeline is default focused. Direction previews, OK commits, idle commits,
    # repeated directions accumulate before the seek, Back can cancel without exit.
    assert hud.property('region') == 'timeline'
    base = player.position()
    key(right)
    goal = hud.property('targetMs')
    assert goal >= base + 9000 and abs(player.position() - base) < 500
    key(ok)
    poll(lambda: abs(player.position() - goal) < 500)
    assert player.playbackState() == QMediaPlayer.PausedState
    base = player.position()
    key(left)
    key(back)
    assert not hud.property('editing') and abs(base - player.position()) < 500 and w.property('playback')
    key(right)
    key(right)
    goal = hud.property('targetMs')
    assert goal >= base + 19000
    poll(lambda: not hud.property('editing') and abs(player.position() - goal) < 500)
    # Point/click and drag route through an actual scene item, independent of resolution.
    track = w.findChild(QQuickItem, 'scrubBar')
    a = track.mapToScene(QPointF(track.width() * 0.5, 25)).toPoint()
    z = track.mapToScene(QPointF(track.width() * 0.72, 25)).toPoint()
    QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(w, z, 20)
    QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, z)
    poll(lambda: 0.69 < player.position() / player.duration() < 0.75)
    shot('Marquee-tijdlijn')
    # Audio names and selected states reflect Qt, not guessed ordinal labels.
    key(down)
    key(right)
    key(ok)
    assert hud.property('sheet') == 'audio'
    assert any('Japans' in r['title'] for r in prop(hud, 'audioOptions')), prop(hud, 'audioOptions')
    assert any('Engels' in r['title'] for r in prop(hud, 'audioOptions'))
    key(down)
    key(ok)
    assert player.activeAudioTrack() == 1 and hud.property('sheet') == '' and hud.property('region') == 'actions'
    key(right)
    key(ok)
    assert hud.property('sheet') == 'subtitle'
    sr = prop(hud, 'subtitleOptions')
    assert sr[0]['title'] == 'Uit' and sr[1]['kind'] == 'internal' and sr[1]['title'] == 'Frans', sr
    assert sr[2]['title'] == external[0] and sr[2]['kind'] == 'external'
    # Embedded French selected, then external English replaces it (never both).
    key(up)
    key(ok)
    assert player.activeSubtitleTrack() == 0 and hud.property('externalIndex') == -1
    visible_summary('Frans')
    key(ok)
    key(down)
    key(ok)
    assert hud.property('externalIndex') == 0 and player.activeSubtitleTrack() == -1
    poll(
        lambda: (
            b.subtitleAt(int(player.position())) == 'Follow the last light home.'
            and w.property('cue') == 'Follow the last light home.'
        )
    )
    key(ok)
    assert hud.property('sheetIndex') == 2
    visible_summary(external[0])
    shot('Marquee-ondertitels')
    # Off-screen choices remain reachable and cancel without changing the choice.
    for _ in range(12):
        key(down)
    assert hud.property('sheetIndex') == len(sr) - 1
    key(back)
    assert hud.property('externalIndex') == 0 and w.property('playback') and hud.property('sheet') == ''
    key(ok)
    key(up)
    key(up)
    key(ok)
    assert player.activeSubtitleTrack() == -1 and hud.property('externalIndex') == -1
    visible_summary('Uit')
    # A native Qt active-track change happens after stream discovery, without
    # reopening the track sheet. The chip must never retain its old 'Uit'.
    player.setActiveSubtitleTrack(0)
    poll(lambda: prop(hud, 'currentSubtitle') == 'Frans', 1.5)
    visible_summary('Frans')
    key(ok)
    assert hud.property('sheetIndex') == 1
    key(back)
    visible_summary('Frans')
    player.setActiveSubtitleTrack(-1)
    poll(lambda: prop(hud, 'currentSubtitle') == 'Uit', 1.5)
    visible_summary('Uit')
    assert not w.findChild(QObject, 'externalCaption').property('visible')
    # First Forward closes the HUD, never stops/changes the title. Another
    # Forward with controls hidden does not pop the route. OK opens it again.
    key(K.Key_Forward)
    assert not hud.property('controlsShown') and w.property('playback')
    key(K.Key_Forward)
    assert w.property('playback') and not hud.property('controlsShown')
    key(ok)
    assert hud.property('controlsShown')
    for forward in (K.Key_AudioForward, K.Key_F7, K.Key_MediaNext):
        key(forward)
        assert w.property('playback') and not hud.property('controlsShown')
        key(ok)
        assert hud.property('controlsShown')
    last = player.position()
    key(back)
    assert not hud.property('controlsShown') and w.property('playback')
    assert w.press(K.Key_Escape, True) and w.property('playback')  # held button
    key(back)
    poll(lambda: any('/Stopped' in ev for ev, _ in events))
    assert not b.receiver.IsPlaying() and not hud.property('sheet') and hud.property('externalIndex') == -1
    stop = next(d for ev, d in events if ev.endswith('/Stopped'))
    assert abs(stop['PositionTicks'] / 10000 - last) < 800
    # New session: English preference excludes forced captions and explicit Off
    # survives late metadata. No previous captions leak into the new session.
    assert w.property('mode') == 'detail'
    streams.insert(
        3, {'Type': 'Subtitle', 'IsExternal': True, 'DisplayTitle': 'English', 'IsForced': True, 'Index': 33}
    )
    streams[4].update(DisplayTitle='SDH', Language='eng')  # language is metadata, not necessarily in title
    assert b.subtitlePolicy == 'english'
    key(ok)
    poll(lambda: w.property('started') and hud.property('defaultApplied') and hud.property('externalIndex') == 1)
    visible_summary(prop(hud, 'subtitleOptions')[3]['title'])
    assert w.property('cue') in ('', 'Follow the last light home.')
    key(down)
    key(right)
    key(right)
    key(ok)
    assert hud.property('sheetIndex') == 3
    for _ in range(3):
        key(up)
    key(ok)
    assert hud.property('externalIndex') == -1
    QTest.qWait(500)
    assert hud.property('externalIndex') == -1 and player.activeSubtitleTrack() == -1
    key(back)
    assert w.property('playback')
    key(back)
    poll(lambda: len([ev for ev, _ in events if ev.endswith('/Stopped')]) == 2)
    for preference in ('off', 'manual'):
        b.setPref('subtitle', preference)
        assert b.subtitlePolicy == preference
        key(ok)
        poll(lambda: w.property('started') and hud.property('defaultApplied'))
        assert hud.property('externalIndex') == -1
        if preference == 'off':
            assert player.activeSubtitleTrack() == -1
        key(back)
        assert w.property('playback')
        key(back)
        poll(lambda: not w.property('playback'))

    # Realistic same-item resume with a native English track and no sidecar.
    # No interim externalIndex change to incidentally refresh the closed chip.
    english_mkv = folder / 'embedded-english.mkv'
    subprocess.run(
        [
            'ffmpeg',
            '-hide_banner',
            '-loglevel',
            'error',
            '-i',
            str(f),
            '-map',
            '0',
            '-c',
            'copy',
            '-metadata:s:s:0',
            'language=eng',
            '-metadata:s:s:0',
            'title=Full dialogue',
            str(english_mkv),
        ],
        check=True,
    )
    media = english_mkv.read_bytes()
    streams[:] = streams[:2] + [dict(Type='Subtitle', Index=3, Language='eng', DisplayTitle='Engels')]
    b.setPref('subtitle', 'english')
    key(ok)
    poll(lambda: w.property('started') and hud.property('defaultApplied') and player.activeSubtitleTrack() == 0)
    assert hud.property('externalIndex') == -1
    visible_summary('Engels')
    # First OK can re-open a hidden HUD and still show the correct label
    # without entering the sheet. Pausing/resuming keeps the active track.
    key(back)
    assert not hud.property('controlsShown')
    key(ok)
    visible_summary('Engels')
    key(K.Key_Space)
    poll(lambda: player.playbackState() == QMediaPlayer.PausedState)
    key(K.Key_Space)
    poll(lambda: player.playbackState() == QMediaPlayer.PlayingState)
    visible_summary('Engels')
    key(down)
    key(right)
    key(right)
    key(ok)
    assert hud.property('sheetIndex') == 1
    assert prop(hud, 'subtitleOptions')[1]['title'] == 'Engels'
    key(back)
    visible_summary('Engels')
    key(back)
    key(back)
    poll(lambda: not w.property('playback'))

    # Exercise selection, original ASS, VTT fallback, and out-of-order
    # responses through the backend itself (no real server or user data).
    from io import BytesIO
    from urllib.error import HTTPError

    class TextServer:
        def __init__(self):
            self.paths = []

        def request(self, path, headers):
            self.paths.append(path)
            if path == '/missing/Stream.ass':
                raise HTTPError(path, 404, 'missing', {}, None)
            if path.endswith('.vtt'):
                return BytesIO(b'WEBVTT\n\n00:00.000 --> 00:01.000\n{\\i1}Fallback{\\i0}\n')
            return BytesIO(
                (
                    '[Events]\nFormat: Layer, Start, End, Text\n'
                    'Dialogue: 0,0:00:00.00,0:00:01.00,{\\an8}Source, with commas\n'
                ).encode('utf-16')
            )

    server = TextServer()
    b.playing = (server, {})
    b.externalTracks = [('Source', '/original/Stream.ass'), ('Second', '/missing/Stream.ass')]
    b.pickSubtitle(0)
    poll(lambda: b.subtitleAt(500) == 'Source, with commas')
    assert server.paths == ['/original/Stream.ass']
    b.pickSubtitle(1)
    poll(lambda: b.subtitleAt(500) == '<i>Fallback</i>')
    assert server.paths[-2:] == ['/missing/Stream.ass', '/missing/Stream.vtt']
    assert b.subtitleAt(1000) == ''
    b.pickSubtitle(0)
    b.pickSubtitle(-1)
    QTest.qWait(120)
    assert b.subtitleAt(500) == ''
    b.playing = None
    print('PASS native sidecar ASS, WebVTT fallback, expiry, deselection during fetch')
    assert transfers and all('dummy' in x for x in headers)
    print(
        'PASS native English at resume, sidecars/off, actual chip matches active track and menu after unnotified decoder changes; actual decoded video + audible PCM samples; native Home → film → player; HDMI system-default binding, English full sidecar by default, stored Off/Manual preserved, Forward/Back layers, held Back protected, resume, D-pad + drag, UI track choices'
    )
finally:
    b.close()
    h.shutdown()
    h.server_close()
