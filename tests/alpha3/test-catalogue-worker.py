"""Exercise browser operations and progress on Qt without any real account."""

import contextlib
import io
import os
import tempfile
import threading
import time
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from app.main import Backend


def until(cond, *, seconds=4):
    stop = time.monotonic() + seconds
    while not cond():
        if time.monotonic() >= stop:
            raise AssertionError('condition did not complete')
        QTest.qWait(20)


def raise_error(error):
    raise error


def row(title):
    return {'type': 'Movie', 'id': 'j_1', 'src': 'jellyfin', 'title': title, 'imgId': 'img', 'backdropId': 'art'}


class GateCatalog:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.searched = threading.Event()
        self.c = self

    @property
    def snap(self):
        self.entered.set()
        if not self.release.wait(3):
            raise AssertionError('catalogue test timed out')
        return {'library': [row('Private old title')]}

    def items(self, **params):
        self.searched.set()
        raise KeyError('https://secret-host/?token=PRIVATE_TOKEN')


class ReplacementCatalog:
    def __init__(self):
        self.accessed = threading.Event()
        self.c = self

    @property
    def snap(self):
        self.accessed.set()
        return {'library': [row('Private new title')]}

    def items(self, **params):
        self.accessed.set()
        return {'Items': []}


def relay():
    return SimpleNamespace(
        url=lambda *args: 'http://127.0.0.1/art', asset=lambda *args: 'http://127.0.0.1/art', close=lambda: None
    )


gui = QGuiApplication([])
with tempfile.TemporaryDirectory() as env:
    with patch.dict(os.environ, {'XDG_CONFIG_HOME': env, 'XDG_DATA_HOME': env, 'XDG_CACHE_HOME': env}):
        backend = Backend()
        backend.setInterfaceLanguage('nl')
        messages = []
        rows = []
        backend.failed.connect(lambda tag, msg: messages.append((tag, msg)))
        backend.content.connect(lambda *args: rows.append(args))
        diag = io.StringIO()
        old = GateCatalog()
        try:
            with contextlib.redirect_stderr(diag):
                backend.async_('browse', lambda: raise_error(KeyError('PRIVATE_TOKEN')), lambda _: None)
                until(lambda: len(messages) == 1)
                backend.async_('browse', lambda: raise_error(urllib.error.URLError('PRIVATE_HOST')), lambda _: None)
                until(lambda: len(messages) == 2)
                backend.async_('browse', lambda: None, lambda _: raise_error(TypeError('PRIVATE_TOKEN')))
                until(lambda: len(messages) == 3)
                assert [line[1] for line in messages] == [
                    'Er ging iets mis in Marquee. Probeer opnieuw.',
                    'De server is niet bereikbaar. Controleer het adres en de verbinding.',
                    'Er ging iets mis in Marquee. Probeer opnieuw.',
                ], messages
                replacement = ReplacementCatalog()
                backend.catalogs['jellyfin'] = old
                backend.relays['jellyfin'] = relay()
                backend.fetch('search', '', 'Private', 0)
                until(old.entered.is_set)
                # Change the same dictionary in place while the worker is in
                # flight, as account selection/logout does in the app.
                backend.catalogs['jellyfin'] = replacement
                backend.relays['jellyfin'] = relay()
                backend.epoch += 1
                backend.changed.emit()
                old.release.set()
                until(old.searched.is_set)
                QTest.qWait(100)
                assert not replacement.accessed.is_set(), 'old request reached replacement account'
                assert not rows, 'stale results reached the UI'
                backend.fetch('search', '', 'Private', 0)
                until(lambda: len(rows) == 1)
                assert [r['title'] for r in rows[0][1]] == ['Private new title']
                # Display ordering uses one preference on GUI and worker;
                # merging keeps both provider IDs, including with Auto.
                p = dict(row('Shared title'), id='p_1', src='plex', guids=['imdb://tt100'])
                j = dict(row('Shared title'), id='j_1', src='jellyfin', guids=['imdb://tt100'])
                for provider, title, api in (
                    ('plex', p, SimpleNamespace(browse=lambda *a, **k: {}, convert=lambda x: x)),
                    ('jellyfin', j, SimpleNamespace(items=lambda **k: {'Items': []})),
                ):
                    backend.catalogs[provider] = SimpleNamespace(snap={'library': [title]}, c=api)
                    backend.relays[provider] = relay()
                for selected, expected in (('plex', 'plex'), ('jellyfin', 'jellyfin'), ('auto', 'jellyfin')):
                    backend.setPreferred(selected)
                    assert backend.cataloguePreference == expected
                    direct = backend.all_('library')
                    assert len(direct) == 1 and direct[0]['src'] == expected, direct
                    assert set(direct[0]['copies']) == {'p_1', 'j_1'}
                    count = len(rows)
                    backend.fetch('search', '', 'Shared', 0)
                    until(lambda: len(rows) == count + 1)
                    results = rows[-1][1]
                    assert len(results) == 1 and results[0]['src'] == expected, results
                    assert set(results[0]['copies']) == {'p_1', 'j_1'}
                client = SimpleNamespace(json=lambda *args, **kwargs: raise_error(KeyError('PRIVATE_TOKEN')))
                backend.reports.put((client, '/Progress', {}))
                until(lambda: 'operation=progress' in diag.getvalue())
                seen = diag.getvalue()
                for value in (
                    'category=internal type=KeyError',
                    'category=network type=URLError',
                    'operation=search-episodes provider=jellyfin',
                    'operation=progress provider=jellyfin',
                ):
                    assert value in seen, value
                assert all(x not in seen for x in ('PRIVATE_TOKEN', 'PRIVATE_HOST', 'secret-host')), seen
        finally:
            old.release.set()
            backend.close()
print('PASS: Qt async diagnostics are safe; account snapshot, stale Qt results, and progress tested')
