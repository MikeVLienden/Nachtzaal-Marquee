import os, sys, tempfile, threading
from unittest.mock import patch
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
        XDG_CONFIG_HOME=work,
        XDG_CACHE_HOME=work,
        XDG_DATA_HOME=work,
    )
    from PySide6.QtCore import Qt, QPointF, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from shiboken6 import delete
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from app.main import Backend
    from app import main as backend_code

    class TestBackend(Backend):
        @Slot()
        def startPlexPin(self):
            self.pin_calls += 1

        @Slot(str)
        def quickConnect(self, _url):
            self.quick_calls += 1

        @Slot()
        def home(self):
            self.homeLoaded.emit([])

        @Slot(str, str, str, int)
        def fetch(self, section, id, query, start):
            self.content.emit(section, [], id, False)

        def links(self, *providers):
            self.catalogs = dict.fromkeys(providers)
            self.changed.emit()

    app = QGuiApplication([])
    b = TestBackend(allow_display=False)
    b.pin_calls = 0
    b.quick_calls = 0
    e = QQmlApplicationEngine()

    def set_language(lang):
        b.setInterfaceLanguage(lang)
        assert b.interfaceLanguage == lang
        e.setUiLanguage(lang)

    set_language('nl')
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    try:
        e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
        assert e.rootObjects(), errors
        w = e.rootObjects()[0]

        def tick():
            QTest.qWait(120)
            app.processEvents()

        def key(k):
            QTest.keyClick(w, k)
            tick()

        def click(item):
            QTest.mouseClick(
                w,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint(),
            )
            tick()

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def button(name):
            return next(x for x in walk(w.contentItem()) if x.objectName() == name and x.isVisible())

        w.resize(1280, 720)
        tick()
        for tab in (0, 1, 2):
            w.activateTab(tab)
            tick()
            for name, expected in [('addPlex', 'plexlogin'), ('addJellyfin', 'login')]:
                click(button(name))
                assert w.property('mode') == expected, (tab, name)
                key(Qt.Key_Escape)
                assert w.property('tab') == tab
        w.activateTab(1)
        w.setProperty('providerIndex', 0)
        tick()
        key(Qt.Key_Right)
        assert w.property('zone') == 'empty'
        key(Qt.Key_Return)
        assert w.property('mode') == 'plexlogin' and b.pin_calls == 0
        key(Qt.Key_Escape)
        key(Qt.Key_Right)
        key(Qt.Key_Return)
        assert w.property('mode') == 'login'
        assert b.pin_calls == 0

        # The real Settings UI must react to provider changes without relaunching.
        def capture(filename):
            if out := os.environ.get('MARQUEE_SETTINGS_SCREENSHOTS'):
                image = w.grabWindow()
                assert not image.isNull() and image.save(str(Path(out) / filename))

        def visible(name):
            return any(x.objectName() == name and x.isVisible() for x in walk(w.contentItem()))

        def check_action_row(code_label, *names):
            items = [button(name) for name in names]
            assert [item.property('text') for item in items] == ['Inloggen', code_label, 'Terug']
            positions = [item.mapToScene(QPointF(0, 0)) for item in items]
            assert len({point.y() for point in positions}) == 1
            assert positions[0].x() < positions[1].x() < positions[2].x()

        def labels():
            return {
                x.property('text')
                for x in walk(w.contentItem())
                if x.isVisible() and x.metaObject().indexOfProperty('text') >= 0
            }

        def assert_server_rows(dual):
            texts = labels()
            assert {'Plex', 'Jellyfin'} <= texts, texts
            assert ('Voorkeur Afspelen Content' in texts) == dual, texts
            assert 'Plex Handmatig Koppelen' not in texts
            assert not ({'Afmelden Bij Plex', 'Afmelden Bij Jellyfin'} & texts)

        pref = lambda: visible('sourcePreferenceSheet')
        w.resize(1920, 1080)
        w.activateTab(3)
        tick()
        key(Qt.Key_Right)
        assert w.property('zone') == 'content'
        # From the section list, both Enter and Right open the selected section.
        for section in range(3):
            assert w.property('settingsSection') == section
            for activation in (Qt.Key_Return, Qt.Key_Right):
                key(activation)
                assert w.property('zone') == 'settingsRows'
                assert w.property('settingsSection') == section and w.property('pos') == 0
                key(Qt.Key_Left)
                assert w.property('zone') == 'content'
            if section < 2:
                key(Qt.Key_Down)
        key(Qt.Key_Up)
        key(Qt.Key_Up)
        key(Qt.Key_Return)
        assert w.property('zone') == 'settingsRows'
        assert not any('Open onderdeel' in (label or '') for label in labels())
        assert_server_rows(False)
        capture('01-Servers-geen-koppelingen.png')
        key(Qt.Key_Return)
        assert w.property('mode') == 'login'
        assert not visible('jellyfinSignOut')
        check_action_row('Quick Connect', 'jellyfinLogin', 'jellyfinQuickConnect', 'jellyfinBack')
        capture('02-Jellyfin-koppelen.png')
        for _ in range(3):
            key(Qt.Key_Down)
        assert button('jellyfinLogin').hasActiveFocus()
        key(Qt.Key_Down)
        assert button('jellyfinLogin').hasActiveFocus()
        key(Qt.Key_Right)
        assert button('jellyfinQuickConnect').hasActiveFocus()
        key(Qt.Key_Right)
        assert button('jellyfinBack').hasActiveFocus()
        key(Qt.Key_Left)
        key(Qt.Key_Return)
        assert b.quick_calls == 1 and w.property('mode') == 'pair'
        key(Qt.Key_Escape)
        assert w.property('mode') == 'login' and button('jellyfinQuickConnect').hasActiveFocus()
        key(Qt.Key_Escape)
        assert w.property('zone') == 'settingsRows' and w.property('pos') == 0
        key(Qt.Key_Down)
        assert w.property('pos') == 1
        key(Qt.Key_Return)
        assert w.property('mode') == 'plexlogin' and b.pin_calls == 0
        assert visible('plexServerAddress') and visible('plexServerToken') and not visible('plexSignOut')
        check_action_row('Code Connect', 'plexLogin', 'plexPairWithCode', 'plexBack')
        example = 'http://192.168.1.1:32400'

        def check_plex_help(title, token_step, remote_access, recommendation):
            assert button('plexSettingsTitle').property('text') == title
            address_help = button('plexServerHelp')
            assert example in address_help.property('text') and '/web' in address_help.property('text')
            assert remote_access in address_help.property('text')
            token_help = button('plexTokenHelp')
            assert token_step in token_help.property('text') and 'X-Plex-Token=' in token_help.property('text')
            assert example in button('plexServerAddress').property('placeholderText')
            assert token_help.property('text').endswith(
                ('plak die in het tokenveld.', 'paste it into the token field.')
            )
            code_help = button('plexCodeConnectHelp')
            assert recommendation in code_help.property('text') and 'plex.tv/link' in code_help.property('text')
            for item in (address_help, token_help, code_help):
                assert item.property('lineCount') > 1
                assert not item.property('truncated')
                assert item.property('contentWidth') <= item.width()
            back = button('plexBack')
            assert back.mapToScene(QPointF(back.width(), back.height())).y() < w.height()

        w.resize(1280, 720)
        tick()
        check_plex_help(
            'Plex Instellingen', 'XML weergeven', 'Externe Toegang in Plex', 'Kies bij voorkeur Code Connect.'
        )
        set_language('en')
        tick()
        check_plex_help('Plex Settings', 'View XML', 'Remote Access in Plex', 'We recommend Code Connect.')
        set_language('nl')
        w.resize(1920, 1080)
        tick()
        capture('03-Plex-koppelen.png')
        for _ in range(2):
            key(Qt.Key_Down)
        assert button('plexLogin').hasActiveFocus()
        key(Qt.Key_Down)
        assert button('plexLogin').hasActiveFocus()
        key(Qt.Key_Right)
        assert button('plexPairWithCode').hasActiveFocus()
        key(Qt.Key_Right)
        assert button('plexBack').hasActiveFocus()
        key(Qt.Key_Left)
        key(Qt.Key_Return)
        assert b.pin_calls == 1 and w.property('mode') == 'pair'
        key(Qt.Key_Escape)
        assert w.property('mode') == 'plexlogin' and button('plexPairWithCode').hasActiveFocus()
        key(Qt.Key_Escape)
        assert w.property('zone') == 'settingsRows' and w.property('pos') == 1
        for single in ('plex', 'jellyfin'):
            b.links(single)
            tick()
            assert_server_rows(False)
            key(Qt.Key_Down)
            assert w.property('pos') == 2  # SMB is available even with one account
            key(Qt.Key_Up)
            assert w.property('pos') == 1
            w.settingsAction(2)
            tick()
            assert not pref()
        b.links('plex', 'jellyfin')
        tick()
        assert_server_rows(True)
        rows = w.property('settingSections').toVariant()[0]['rows']
        assert rows[0][2] == rows[1][2] == 'Verbonden · Koppeling Wijzigen'
        capture('04-Servers-beide-gekoppeld.png')
        set_language('en')
        tick()
        rows = w.property('settingSections').toVariant()[0]['rows']
        assert rows[0][2] == rows[1][2] == 'Connected · Change Connection'
        set_language('nl')
        tick()
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert pref()
        capture('05-Voorkeur-afspelen.png')
        key(Qt.Key_Up)
        key(Qt.Key_Return)
        assert b.preferred == 'jellyfin'
        key(Qt.Key_Return)
        assert pref()
        b.links('plex')
        tick()
        assert not pref() and w.property('pos') == 1 and b.preferred == 'jellyfin'
        assert_server_rows(False)
        key(Qt.Key_Return)
        assert w.property('mode') == 'plexlogin'
        for _ in range(2):
            key(Qt.Key_Down)
        for action in ('plexLogin', 'plexPairWithCode', 'plexBack'):
            if action != 'plexLogin':
                key(Qt.Key_Up)
                assert button('plexBack').hasActiveFocus()
                if action == 'plexPairWithCode':
                    key(Qt.Key_Left)
            assert button(action).hasActiveFocus()
            key(Qt.Key_Down)
            assert button('plexSignOut').hasActiveFocus()
            assert not visible('providerLogoutDialog')
        key(Qt.Key_Return)
        assert visible('providerLogoutDialog')
        key(Qt.Key_Escape)
        assert button('plexSignOut').hasActiveFocus()
        key(Qt.Key_Escape)
        assert w.property('zone') == 'settingsRows'
        b.links('jellyfin')
        tick()
        key(Qt.Key_Up)
        key(Qt.Key_Return)
        assert w.property('mode') == 'login'
        for _ in range(3):
            key(Qt.Key_Down)
        for action in ('jellyfinLogin', 'jellyfinQuickConnect', 'jellyfinBack'):
            if action != 'jellyfinLogin':
                key(Qt.Key_Up)
                assert button('jellyfinBack').hasActiveFocus()
                if action == 'jellyfinQuickConnect':
                    key(Qt.Key_Left)
            assert button(action).hasActiveFocus()
            key(Qt.Key_Down)
            assert button('jellyfinSignOut').hasActiveFocus()
            assert not visible('providerLogoutDialog')
        key(Qt.Key_Return)
        assert visible('providerLogoutDialog')
        key(Qt.Key_Escape)
        assert button('jellyfinSignOut').hasActiveFocus()
        # No navigation route may apply a response after the form has been left.
        for provider, login, back in [('jellyfin', 'jellyfinLogin', 'jellyfinBack'), ('plex', 'plexLogin', 'plexBack')]:
            for route, destination in [('back', (3, 'settings')), ('home', (0, 'home')), ('search', (1, 'grid'))]:
                b.links(provider)
                tick()
                w.activateTab(3)
                tick()
                key(Qt.Key_Right)
                key(Qt.Key_Return)
                w.setProperty('pos', 0 if provider == 'jellyfin' else 1)
                key(Qt.Key_Return)
                released = threading.Event()
                entered = threading.Event()
                delivered = threading.Event()

                def response(*_):
                    entered.set()
                    assert released.wait(3)
                    return {'token': 'fixture'}

                class DelayedClient:
                    token = 'fixture'
                    base = 'http://127.0.0.1'

                    def __init__(self, *args, **kwargs):
                        pass

                    login = libraries = response

                def delivered_callback(_):
                    delivered.set()

                b.done.connect(delivered_callback, Qt.ConnectionType.DirectConnection)
                try:
                    with (
                        patch.object(backend_code, 'Client' if provider == 'jellyfin' else 'Plex', DelayedClient),
                        patch.object(b, '_storeAccountState') as persist,
                    ):
                        click(button(login))
                        assert entered.is_set() and w.property('busy')
                        if route == 'back':
                            click(button(back))
                        elif route == 'home':
                            b.remote_home()
                            tick()
                        else:
                            b.remote_search('Some film')
                            tick()
                        assert (w.property('tab'), w.property('mode')) == destination
                        released.set()
                        assert delivered.wait(3)
                        tick()
                        persist.assert_not_called()
                        assert (w.property('tab'), w.property('mode')) == destination
                        assert provider in b.catalogs
                finally:
                    released.set()
                    b.done.disconnect(delivered_callback)

        w.activateTab(3)
        tick()
        key(Qt.Key_Right)
        key(Qt.Key_Return)

        set_language('en')
        tick()
        for provider, sign_out in [('jellyfin', 'jellyfinSignOut'), ('plex', 'plexSignOut')]:
            b.links(provider)
            tick()
            w.setProperty('pos', 0 if provider == 'jellyfin' else 1)
            key(Qt.Key_Return)
            form = w.property('mode')
            with patch.object(Path, 'unlink', side_effect=OSError('read only')):
                click(button(sign_out))
                assert visible('providerLogoutDialog')
                key(Qt.Key_Right)
                key(Qt.Key_Return)
                assert w.property('mode') == form and provider in b.catalogs
                name = {'jellyfin': 'Jellyfin', 'plex': 'Plex'}[provider]
                assert w.property('message') == f'Could not remove your {name} connection. Check Nachtzaal storage.'
            click(button(sign_out))
            assert visible('providerLogoutDialog')
            key(Qt.Key_Right)
            key(Qt.Key_Return)
            assert w.property('mode') == 'home' and provider not in b.catalogs
            w.activateTab(3)
            tick()
            key(Qt.Key_Right)
            key(Qt.Key_Return)
        assert not errors, errors
    finally:
        delete(e)  # Tear down bindings while hub is still alive.
        b.close()
    print(
        'PASS: Plex and Jellyfin clicks on Home, Films, Series; provider-specific pairing and sign-out controls; dynamic source preference; delayed login cancellation; sign-out error and success; no outbound login.'
    )
