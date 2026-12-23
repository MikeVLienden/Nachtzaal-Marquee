"""Remote-only three-episode and empty search flows. No server, personal data or watch history."""

import os, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(os.environ.get('MARQUEE_QA_SOURCE', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
folder = Path(tmp.name)
os.environ.update(
    QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=tmp.name, XDG_CACHE_HOME=tmp.name
)
from PySide6.QtCore import Qt, QUrl, QObject, QTimer, Slot, QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from PySide6.QtQuick import QQuickItem
from PySide6.QtMultimedia import QMediaPlayer
from app.main import Backend

app = QGuiApplication([])
shots = os.environ.get('MARQUEE_SHOTS_DIR')
for i, c in enumerate(('navy', 'teal', 'purple'), 1):
    subprocess.run(
        [
            'ffmpeg',
            '-loglevel',
            'error',
            '-f',
            'lavfi',
            '-i',
            'color=c=' + c + ':s=320x180:r=8',
            '-t',
            '1.75',
            '-threads',
            '1',
            '-c:v',
            'mpeg4',
            str(folder / f'e{i}.mp4'),
        ],
        check=True,
    )


def mr(id, type, title):
    return dict(
        id=id,
        type=type,
        title=title,
        sub='Geanimeerde testserie',
        overview='Fictieve titel voor deze bedieningstest.',
        poster='',
        backdrop='',
        progress=0,
    )


show = mr('show', 'Series', 'Lichtspoor')
season = mr('season', 'Season', 'Seizoen 1')
movie = mr('film', 'Movie', 'Fictieve film')
episodes = [
    dict(mr('e' + str(i), 'Episode', f'S1:E{i} · ' + t), season=1, episode=i)
    for i, t in enumerate(('De brug', 'Tegenlicht', 'Zonsopgang'), 1)
]
next_season = dict(mr('e4', 'Episode', 'S2:E1 · Nieuw begin'), season=2, episode=1)


class Demo(Backend):
    def __init__(self):
        super().__init__()
        self.catalogs = {'fixture': None}
        self.played = []
        self.returns = []
        self.events = []
        self.resumeHome = False
        self.crossSeason = False
        self.nextDelay = 16
        self.introFixture = False

    @Slot()
    def home(self):
        shelf = (
            dict(key='resume', title='Verder kijken', items=[episodes[2], movie])
            if self.resumeHome
            else dict(key='series', title='Nieuw in series', items=[show])
        )
        QTimer.singleShot(20, lambda: self.homeLoaded.emit([shelf]))

    @Slot(int, str)
    def lookupNextEpisode(self, ticket, itemid):
        chain = episodes + [next_season] if self.crossSeason else episodes
        idx = next((i for i, row in enumerate(chain) if row['id'] == itemid), -1)
        result = chain[idx + 1] if 0 <= idx < len(chain) - 1 else {}
        QTimer.singleShot(self.nextDelay, lambda: self.nextEpisodeReady.emit(ticket, result))

    @Slot(int, str)
    def lookupEpisodeShelf(self, ticket, itemid):
        QTimer.singleShot(
            65, lambda: self.episodeShelfReady.emit(ticket, episodes if itemid in ('e1', 'e2', 'e3') else [])
        )

    @Slot(str, str, str, int)
    def fetch(self, g, who, query, start):
        rows = (
            [show]
            if g == 'series' or g == 'search' and query.lower() == 'lichtspoor'
            else [season]
            if who == 'show'
            else episodes
            if who == 'season'
            else []
        )
        QTimer.singleShot(20, lambda: self.content.emit(g, rows, who, False))

    @Slot(str, int, bool)
    def report(self, event, ms, paused):
        self.events.append((event, ms, paused))

    @Slot()
    def returnHere(self):
        # Represent the external stop+restored handshake, without launching or touching a real game.
        assert self.ext and not self.closePending
        self.returns.append(self.ext)
        self.closePending = True
        self.changed.emit()

    def finishExternal(self):
        appid = self.ext
        self.ext = ''
        self.closePending = False
        self.changed.emit()
        self.restored.emit(appid)

    @Slot(str, 'QVariantList')
    def preparePlayWithCopies(self, itemid, hints):
        self.played.append(itemid)
        asset = (itemid if itemid in ('e1', 'e2', 'e3') else 'e1') + '.mp4'
        title = next(x['title'] for x in episodes + [next_season, movie] if x['id'] == itemid)
        url = QUrl.fromLocalFile(str(folder / asset)).toString()
        QTimer.singleShot(10, lambda: self.playReady.emit(url, title, 0))
        if self.introFixture and itemid == 'e3':
            QTimer.singleShot(25, lambda: self.introSegmentsReady.emit(url, [dict(start=350, end=1150)]))


b = Demo()
eng = QQmlApplicationEngine()
eng.rootContext().setContextProperty('hub', b)
eng.rootContext().setContextProperty('windowed', True)
warnings = []
eng.warnings.connect(lambda lines: warnings.extend([m.toString() for m in lines]))
eng.load(QUrl.fromLocalFile(str(ROOT / 'app/qml/Main.qml')))
w = eng.rootObjects()[0]
w.resize(3840, 2160)
p = w.findChild(QMediaPlayer, 'mediaEngine')
frames = []
p.videoSink().videoFrameChanged.connect(lambda f: frames.append(b.played[-1]) if f.isValid() and b.played else None)


def prop(obj, k):
    v = obj.property(k)
    return v.toVariant() if hasattr(v, 'toVariant') else v


def v(k):
    return prop(w, k)


def tick(ms=35):
    QTest.qWait(ms)
    app.processEvents()


def wait(f, msg):
    end = time.monotonic() + 7
    while time.monotonic() < end:
        tick(20)
        if f():
            return
    raise AssertionError((msg, v('mode'), v('zone'), b.played, v('nextEpisode'), warnings))


def key(k):
    QTest.keyClick(w, k)
    tick()


def shot(name):
    if shots:
        Path(shots).mkdir(exist_ok=True, parents=True)
        assert w.grabWindow().save(str(Path(shots) / (name + '.png')))


K = Qt.Key
ok = K.Key_Return
back = K.Key_Escape
right = K.Key_Right
down = K.Key_Down


def modal():
    item = w.activeFocusItem()
    while item:
        if item.property('dialogTitle') == 'Volgende aflevering afspelen?':
            return item
        item = item.parentItem()
    return None


mode = sys.argv[1] if len(sys.argv) > 1 else 'all'
if mode in ('all', 'episode'):
    wait(lambda: bool(v('shelves')), 'home')
    key(right)
    key(ok)
    wait(lambda: len(v('listing')) == 1 and v('listing')[0]['id'] == 'season', 'seasons')
    key(ok)
    wait(lambda: len(v('listing')) == 3, 'episode list')
    key(ok)
    key(ok)
    for n in (2, 3):
        wait(lambda: modal() is not None, 'EndOfMedia should offer next')
        candidate = v('nextEpisode')['id']
        print('Ready to offer', candidate, 'after', b.played, flush=True)
        assert candidate == 'e' + str(n), ('Wrong proposed episode', candidate, b.played)
        if n == 2:
            shot('Marquee-fixture-volgende-aflevering-4K')
        if modal().property('choice') != 1:
            key(right)
        key(ok)
        wait(lambda: v('playback') and b.played[-1] == 'e' + str(n), 'play next')
    wait(lambda: not v('playback'), 'final credits')
    assert b.played == ['e1', 'e2', 'e3'] and set(frames) == set(b.played) and modal() is None, (b.played, set(frames))
    assert v('detail')['id'] == 'e3'
    key(back)
    assert v('mode') == 'grid' and v('zone') == 'content' and v('pos') == 2, (v('mode'), v('zone'), v('pos'))
    print('OK Home → series → season → E1 → E2 → E3: each decoded, no E4 offer; Back highlights E3.', flush=True)
if mode in ('all', 'search'):
    w.activateTab(0)
    key(down)
    key(down)
    key(down)
    assert v('tab') == 3
    key(right)
    field = w.findChild(QObject, 'search')
    assert w.activeFocusItem().objectName() == 'tvSearchKeyboard'

    def typeword(value):
        field.setProperty('text', '')
        for c in value:
            QTest.keyClick(w, ord(c.upper()))

    typeword('verdwaald')
    key(ok)
    wait(lambda: not v('busy'), 'search')
    shot('Marquee-fixture-zoeken-geen-resultaten-4K')

    def texts(i):
        if not i.isVisible():
            return []
        t = i.property('text')
        return ([t] if isinstance(t, str) and t else []) + [v for child in i.childItems() for v in texts(child)]

    rendered = texts(w.contentItem())
    print(
        'Search no-match; focused=' + str(w.activeFocusItem().objectName()) + '; visible text=' + str(rendered),
        flush=True,
    )
    assert any('Geen' in t and ('resultat' in t or 'titels' in t) for t in rendered) and w.activeFocusItem() == field
    key(K.Key_Up)
    assert v('zone') == 'header' and v('tab') == 3
    key(right)
    typeword('lichtspoor')
    key(ok)
    wait(lambda: len(v('listing')) == 1, 'corrected search')
    assert v('zone') == 'content'
    key(ok)
    wait(lambda: v('mode') == 'grid' and v('group') == 'children', 'open matching show')
    key(back)
    assert v('mode') == 'search' and v('listing')[0]['id'] == 'show'
    print(
        'OK Empty search is announced, query editable, Up returns to header, corrected search opens and restores.',
        flush=True,
    )
if mode in ('all', 'home'):
    w.activateTab(0)
    wait(lambda: bool(v('shelves')), 'home')
    key(right)
    key(ok)
    wait(lambda: len(v('listing')) == 1 and v('listing')[0]['id'] == 'season', 'select season')
    key(ok)
    wait(lambda: len(v('listing')) == 3, 'episode list')
    key(ok)
    key(ok)
    wait(lambda: v('playback') and p.position() > 50, 'decoding')
    p.pause()
    # Same RequestReturn entrypoint as the physical USB Home command, called locally to avoid desktop services.
    hud = w.findChild(QObject, 'tvPlayer')
    assert hud.property('controlsShown')
    assert b.receiver.RequestReturn()
    tick()
    assert v('playback') and not v('returnPrompt') and not hud.property('controlsShown')
    assert b.receiver.RequestReturn()
    wait(lambda: v('returnPrompt'), 'return dialog')
    key(right)
    key(ok)
    assert v('playback') and not v('returnPrompt') and not b.returns  # Blijf
    assert b.receiver.RequestReturn()
    key(ok)
    wait(lambda: not v('playback'), 'returned from video')
    print('Home after native video:', v('mode'), 'tab', v('tab'), flush=True)
    assert (
        (v('mode'), v('tab'), v('zone')) == ('home', 0, 'header')
        and not b.returns
        and any(event == '/Stopped' for event, _, __ in b.events)
    )
    # Games must still close through the external backend. Don't dispatch it twice. Keep selected tile.
    w.activateTab(4)
    b.ext = 'chiaki'
    b.changed.emit()
    b.childStarted.emit('chiaki')
    assert b.receiver.RequestReturn()
    key(right)
    key(ok)
    assert not v('returnPrompt') and not b.returns
    assert b.receiver.RequestReturn()
    key(ok)
    assert v('returnPrompt') and b.closePending and b.returns == ['chiaki']
    key(ok)
    assert b.returns == ['chiaki']
    b.finishExternal()
    tick()
    assert not v('returnPrompt') and (v('mode'), v('tab'), v('zone'), v('pos')) == ('games', 4, 'content', 1)
    print(
        'OK Home/Blijf retains native video; confirm saves stop and returns Home; external game still requires acknowledged close and restores its own tile.',
        flush=True,
    )
if mode in ('all', 'next-control'):
    b.resumeHome = True
    b.crossSeason = True
    b.nextDelay = 450
    w.activateTab(0)
    wait(lambda: v('shelves') and v('shelves')[0]['key'] == 'resume', 'continue-watching shelf')
    key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 50, 'resume last episode of first season')
    p.pause()
    hud = w.findChild(QObject, 'tvPlayer')
    # Keep Close selected while asynchronous results insert Next.
    key(down)
    for _ in range(4):
        key(right)
    wait(lambda: hud.property('canAdvance'), 'show title of the next episode across seasons')
    assert hud.property('nextEpisodeTitle') == next_season['title'] and hud.property('actionKey') == 'close'
    key(K.Key_Left)
    assert hud.property('actionKey') == 'episodes'
    key(K.Key_Left)
    assert hud.property('actionKey') == 'next'
    shot('Marquee-fixture-volgende-knop-4K')
    old = len(b.played)
    key(ok)
    wait(lambda: v('playback') and b.played[-1] == 'e4' and p.position() > 30, 'physical player advances')
    assert b.played[old:] == ['e4'] and b.events[-2][0] == '/Stopped'
    p.pause()
    assert not hud.property('canAdvance')
    key(back)
    key(back)
    assert not v('playback') and v('mode') == 'detail'
    key(back)
    assert v('mode') == 'home' and v('col') == 0
    key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 20, 'movie in continue watching')
    p.pause()
    tick(500)
    assert not hud.property('canAdvance') and modal() is None
    key(back)
    key(back)
    key(back)
    # A reply for a closed episode must not leak into a later movie.
    b.nextDelay = 650
    key(K.Key_Left)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 20, 'start another episode')
    key(back)
    key(back)
    key(back)
    key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 20, 'start movie before old lookup returns')
    p.pause()
    tick(700)
    assert not hud.property('canAdvance') and b.played[-1] == 'film'
    w.stopPlay()
    print(
        'OK Verder kijken: direct Next at season boundary via remote; previous position reported, focus stable, no Next for films or stale requests.',
        flush=True,
    )
if mode in ('all', 'intro'):
    b.resumeHome = True
    b.crossSeason = True
    b.nextDelay = 16
    b.introFixture = True
    w.activateTab(0)
    wait(lambda: v('shelves') and v('shelves')[0]['key'] == 'resume', 'continue-watching intro')
    key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 25, 'start marked episode')
    p.pause()
    hud = w.findChild(QObject, 'tvPlayer')
    wait(lambda: bool(prop(hud, 'introSegments')), 'load markers independently')
    p.setPosition(100)
    tick(100)
    assert not hud.property('canSkipIntro')
    p.setPosition(600)
    wait(lambda: hud.property('canSkipIntro'), 'valid position within intro')
    mark = len(b.played)
    key(back)  # close the controls, not playback; the intro stays visible as a mini button.
    mini = hud.findChild(QQuickItem, 'introShortcut')
    assert mini.isVisible() and not hud.property('controlsShown') and v('playback')
    shot('Marquee-fixture-intro-hint-4K')
    key(down)
    assert hud.property('actionKey') == 'intro' and hud.property('controlsShown')
    shot('Marquee-fixture-intro-overlay-4K')
    key(ok)
    wait(lambda: p.position() >= 1150, 'seek to marked end of intro')
    assert p.position() < 1300 and not hud.property('canSkipIntro') and len(b.played) == mark
    assert p.playbackState() == QMediaPlayer.PausedState and v('playback')
    tick(750)
    assert not hud.property('canSkipIntro')
    p.setPosition(600)
    wait(lambda: hud.property('canSkipIntro'), 'rewinding makes the marker actionable again')
    hud.setProperty('introSegments', [dict(start=350, end=2500)])
    tick()
    assert not hud.property('canSkipIntro')  # marker is beyond actual decoded duration
    w.stopPlay()
    key(back)
    key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    wait(lambda: v('playback') and p.position() > 25, 'play unmarked title')
    p.pause()
    tick(120)
    assert not hud.property('canSkipIntro') and not mini.isVisible()
    w.stopPlay()
    print(
        'OK Intro: timed hint, Down → OK seeks same paused video, no auto-seek, rewind restores action, invalid/missing durations hide it.',
        flush=True,
    )
if mode in ('all', 'shelf'):
    b.resumeHome = True
    w.remoteHome()
    w.reloadHome()
    wait(lambda: v('shelves') and v('shelves')[0]['items'][0]['id'] == 'e3', 'resume shelf')
    if v('zone') == 'header':
        key(right)
    key(ok)
    assert v('mode') == 'detail' and not v('playback')
    key(ok)
    hud = w.findChild(QQuickItem, 'tvPlayer')
    wait(lambda: v('playback') and b.played[-1] == 'e3' and v('started'), 'play E3')
    p.pause()
    key(down)
    assert prop(hud, 'sheet') == '', 'Down must not open episodes'
    for _ in range(7):
        if prop(hud, 'actionKey') == 'episodes':
            break
        key(right)
    assert prop(hud, 'actionKey') == 'episodes'
    key(ok)
    wait(lambda: prop(hud, 'sheetIndex') == 2, 'current episode marked')
    shot('Marquee-fixture-afleveringen-2160p')
    key(back)
    assert prop(hud, 'sheet') == '' and v('playback')
    key(ok)
    wait(lambda: prop(hud, 'sheetIndex') == 2, 'reopen')
    key(K.Key_Up)
    key(ok)
    wait(lambda: v('playback') and b.played[-1] == 'e2', 'select earlier E2 via D-pad')
    print(
        'OK Explicit Episodes sheet: current marker, Back, choose earlier episode; Down does not open it.', flush=True
    )

eng.deleteLater()
app.sendPostedEvents(eng, QEvent.Type.DeferredDelete)
unexpected = [
    s for s in warnings if any(e in s for e in ('ReferenceError', 'TypeError', 'Unable to assign', 'Binding loop'))
]
assert not unexpected, unexpected
b.close()
