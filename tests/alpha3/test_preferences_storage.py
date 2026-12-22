"""Exercise the actual Marquee slots against isolated file-based preferences."""

import errno
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtGui import QGuiApplication

from app.core import save_session
from app.main import Backend


class PreferencesStorageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.prefs = self.folder / 'preferences.json'
        self.cfg = self.folder / 'session.json'
        self.plex = self.folder / 'plex.json'
        self.defaults = {'seekStep': 30, 'subtitle': 'off', 'interfaceLanguage': 'en', 'playbackSource': 'plex'}
        self.config = patch('app.main.config_path', return_value=self.cfg)
        self.config.start()
        self.addCleanup(self.config.stop)
        self.receiver = patch('app.main.Receiver.register')
        self.receiver.start()
        self.addCleanup(self.receiver.stop)

    def backend(self):
        backend = Backend()
        self.addCleanup(backend.close)
        return backend

    def test_new_interface_defaults_to_english_but_saved_dutch_wins(self):
        self.assertEqual(self.backend().interfaceLanguage, 'en')
        save_session(self.prefs, {'interfaceLanguage': 'nl'})
        self.assertEqual(self.backend().interfaceLanguage, 'nl')

    def test_bad_plex_does_not_discard_preference_file(self):
        save_session(self.prefs, self.defaults)
        self.plex.write_text('{}')
        self.plex.chmod(0o644)
        backend = self.backend()
        self.assertIn('Plex', backend.startupNote)
        self.assertEqual(backend.interfaceLanguage, 'en')
        self.assertEqual(backend.preferred, 'plex')
        backend.changePreference('resume')
        self.assertEqual(json.loads(self.prefs.read_text()), dict(self.defaults, resume=False))
        self.assertEqual(self.plex.stat().st_mode & 0o777, 0o644)

    def test_unreadable_preferences_are_never_overwritten(self):
        save_session(self.prefs, self.defaults)
        self.prefs.chmod(0o644)
        original = self.prefs.read_bytes()
        backend = self.backend()
        self.assertIn('settings', backend.startupNote)
        notices = []
        backend.failed.connect(lambda tag, msg: notices.append(tag))
        backend.changePreference('resume')
        backend.setPreferred('plex')
        backend.setInterfaceLanguage('nl')
        self.assertEqual(notices, ['preferences', 'sourcePreference', 'language'])
        self.assertEqual(self.prefs.read_bytes(), original)
        self.assertEqual(self.prefs.stat().st_mode & 0o777, 0o644)
        self.assertEqual(backend.prefs, {})

    def test_invalid_preference_json_is_preserved(self):
        self.prefs.write_text('{broken')
        self.prefs.chmod(0o600)
        backend = self.backend()
        backend.changePreference('resume')
        self.assertEqual(self.prefs.read_text(), '{broken')

    def test_invalid_account_field_types_do_not_crash_startup(self):
        save_session(self.cfg, {'server': 'https://jellyfin.invalid', 'uid': [], 'token': ['bad']})
        save_session(self.plex, {'server': 'https://plex.invalid', 'token': {'bad': True}})
        backend = self.backend()
        self.assertFalse(backend.connected)
        self.assertEqual(backend.session, {})
        self.assertEqual(backend.plexSession, {})
        self.assertIn('session', backend.startupNote.lower())
        self.assertIn('plex', backend.startupNote.lower())

    def test_missing_preferences_are_created_securely(self):
        backend = self.backend()
        backend.changePreference('resume')
        self.assertFalse(backend.resumeTitles)
        self.assertEqual(json.loads(self.prefs.read_text()), {'resume': False})
        self.assertEqual(self.prefs.stat().st_mode & 0o777, 0o600)

    def test_write_failure_reports_without_partial_preference_changes(self):
        save_session(self.prefs, self.defaults)
        backend = self.backend()
        notices, changes = [], []
        backend.failed.connect(lambda tag, msg: notices.append(tag))
        backend.changed.connect(lambda: changes.append(True))
        for code in (errno.ENOSPC, errno.EROFS):
            with patch('app.main.save_session', side_effect=OSError(code, os.strerror(code))):
                backend.setPreferred('jellyfin')
                backend.setInterfaceLanguage('nl')
                backend.changePreference('seekStep')
        self.assertEqual(notices, ['sourcePreference', 'language', 'preferences'] * 2)
        self.assertFalse(changes)
        self.assertEqual(backend.prefs, self.defaults)
        self.assertEqual(json.loads(self.prefs.read_text()), self.defaults)

    def test_pairing_write_failure_does_not_activate_a_session(self):
        backend = self.backend()
        notices, signed_in = [], []
        backend.failed.connect(lambda tag, msg: notices.append(tag))
        backend.signedIn.connect(lambda: signed_in.append(True))

        def synchronous_worker(tag, work, success, guard=None):
            data = work()
            if guard is None or guard():
                success(data)

        fake_plex = SimpleNamespace(base='https://plex.invalid', token='fixture', libraries=lambda: [])
        with (
            patch.object(backend, 'async_', side_effect=synchronous_worker),
            patch('app.main.quick', return_value={'token': 'fixture'}),
            patch('app.main.Plex', return_value=fake_plex),
            patch('app.main.save_session', side_effect=OSError(errno.ENOSPC, 'fixture full disk')),
        ):
            backend.quickConnect('https://jellyfin.invalid')
            backend.plexLogin('https://plex.invalid', 'fixture')
        self.assertEqual(notices, ['pair', 'login'])
        self.assertEqual(backend.session, {})
        self.assertEqual(backend.plexSession, {})
        self.assertFalse(backend.connected or signed_in)
        self.assertFalse(self.cfg.exists() or self.plex.exists())


if __name__ == '__main__':
    unittest.main()
