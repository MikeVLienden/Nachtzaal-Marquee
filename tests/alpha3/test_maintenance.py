"""Round-trip backup and authenticated updates without real credentials or network."""

import os
import hashlib
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from app import profile_backup, releases
from app.core import load_session, save_session
from app.i18n import UserMessage, message


def main():
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        profile = root / 'marquee-beelink'
        values = {
            'preferences.json': {'interfaceLanguage': 'nl', 'playbackSource': 'plex'},
            'plex.json': {'server': 'http://192.0.2.10:32400', 'token': 'fake-secret-only'},
            'session.json': {'server': 'https://jellyfin.example', 'token': 'fake-jellyfin', 'uid': 'fake-uid'},
            'hdmi-audio.json': {'device': 'fake-hdmi'},
        }
        for name, value in values.items():
            save_session(profile / name, value)
        save_session(profile / 'catalog-old.json', {'private': True})
        save_session(profile / 'unrelated.json', {'keep': True})
        artifact = root / profile_backup.NAME
        password = 'fictional recovery phrase for tests'
        profile_backup.export(profile, password, output=artifact)
        for short_password in ('7', '#', 'é', ' '):
            short_file = root / 'short.nzb'
            profile_backup.export(profile, short_password, output=short_file)
            assert profile_backup.read(short_password, source=short_file) == values
        plain_file = root / 'plain.nzb'
        profile_backup.export(profile, output=plain_file)
        assert b'fake-secret-only' in plain_file.read_bytes()
        assert profile_backup.read(source=plain_file) == values
        # A checksum alone cannot authenticate a backup, but an entirely
        # empty v2 snapshot should never erase a configured installation.
        empty = dict.fromkeys(profile_backup.PROFILE)
        payload = profile_backup.PLAIN_MAGIC + json.dumps(empty).encode()
        try:
            profile_backup.decode(payload + hashlib.sha256(payload).digest())
        except UserMessage as error:
            assert error.source == profile_backup.INVALID
        else:
            raise AssertionError('Empty passwordless backup accepted')
        bad_plain = root / 'bad-plain.nzb'
        data = plain_file.read_bytes()
        bad_plain.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        try:
            profile_backup.read(source=bad_plain)
        except UserMessage as error:
            assert error.source == profile_backup.INVALID
        else:
            raise AssertionError('Corrupt passwordless backup accepted')
        try:
            profile_backup.read(source=artifact)
        except profile_backup.LegacyPasswordRequired:
            pass
        else:
            raise AssertionError('Encrypted backup did not require the original password')
        label = root / 'label'
        with patch.object(profile_backup, 'LABEL_FILE', label), patch.object(Path, 'is_mount', return_value=True):
            assert profile_backup.partition_name() == 'NZLOGS'  # app-only update on old OS
            label.write_text('Backup\n', encoding='ascii')
            assert profile_backup.partition_name() == 'Backup'
            label.write_text('NZLOGS\n', encoding='ascii')
            assert profile_backup.partition_name() == 'NZLOGS'
        assert (
            message('en', 'De partitie %1 is niet beschikbaar.', 'Backup') == 'The Backup partition is not available.'
        )
        assert (
            message('nl', 'De partitie %1 is niet beschikbaar.', 'NZLOGS') == 'De partitie NZLOGS is niet beschikbaar.'
        )

        assert b'fake-secret' not in artifact.read_bytes()
        before = artifact.read_bytes()
        profile_backup.export(profile, password, output=artifact)
        assert before != artifact.read_bytes()
        for test_password, corrupt in (('not the right password', False), (password, True)):
            bad = root / 'bad.nzb'
            data = artifact.read_bytes()
            bad.write_bytes(data[:-1] + bytes([data[-1] ^ 1]) if corrupt else data)
            try:
                profile_backup.read(test_password, source=bad)
            except UserMessage:
                pass
            else:
                raise AssertionError('Invalid backup accepted')
            assert load_session(profile / 'plex.json') == values['plex.json']
        invalid_values = dict(values)
        invalid_values['session.json'] = {'server': 'https://jellyfin.example', 'uid': [], 'token': ['not-a-token']}
        try:
            profile_backup.decode(profile_backup.encode(invalid_values, password), password)
        except UserMessage:
            pass
        else:
            raise AssertionError('Schema-invalid account backup accepted')
        save_session(profile / 'preferences.json', {'interfaceLanguage': 'en'})
        (profile / 'plex.json').unlink()
        restored = profile_backup.read(password, source=artifact)
        profile_backup.restore(profile, restored)
        assert all(load_session(profile / name) == value for name, value in values.items())
        assert all((profile / name).stat().st_mode & 0o777 == 0o600 for name in values)
        assert load_session(profile / 'unrelated.json') == {'keep': True}
        assert not (profile / 'catalog-old.json').exists()
        restored['plex.json'] = None
        profile_backup.restore(profile, restored)
        assert not (profile / 'plex.json').exists()

        trust = root / 'trust'
        trust.mkdir()
        (trust / 'repository').write_text('owner/repo')
        signing = root / 'offline-key.pem'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', str(signing)], check=True)
        subprocess.run(
            ['openssl', 'pkey', '-in', str(signing), '-pubout', '-out', str(trust / 'release.pem')], check=True
        )

        def bundle(abi=releases.ABI, unsafe=False):
            archive = root / releases.ZIP
            sig = root / releases.SIG
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('release.json', f'{{"abi":"{abi}","tag":"v0.4.0-beta.3"}}')
                for path in ('app/__init__.py', 'app/boot_ui.py', 'app/main.py', 'app/qml/Main.qml'):
                    package.writestr(path, 'fixture')
                if unsafe:
                    package.writestr('app/../should-not-escape', 'fixture')
            subprocess.run(
                [
                    'openssl',
                    'pkeyutl',
                    '-sign',
                    '-rawin',
                    '-inkey',
                    str(signing),
                    '-in',
                    str(archive),
                    '-out',
                    str(sig),
                ],
                check=True,
            )
            return archive.read_bytes(), sig.read_bytes()

        assets = '[{"name":"%s","state":"uploaded"},{"name":"%s","state":"uploaded"}]' % (releases.ZIP, releases.SIG)

        def feed(url, limit):
            assert url.startswith('https://api.github.com/repos/owner/repo/releases?')
            return (
                '[{"tag_name":"v0.4.0","assets":%s},{"tag_name":"v0.4.0-beta.3","prerelease":true,"assets":%s},'
                '{"tag_name":"v0.4.0-beta.2","prerelease":true,"assets":%s},'
                '{"tag_name":"0.4.0-beta.2","prerelease":true,"assets":%s},'
                '{"tag_name":"v1.0.0","draft":true,"assets":%s},{"tag_name":"v0.0.5","assets":[]}]'
                % (assets, assets, assets, assets, assets)
            ).encode()

        assert releases.versions(releases.configured_repo(trust), feed, current_version='0.4.0-beta.2') == [
            {'tag': 'v0.4.0', 'beta': False},
            {'tag': 'v0.4.0-beta.3', 'beta': True},
        ]
        assert not releases.trusted_url('https://github.com.evil.example/test')
        assert not releases.trusted_url('http://github.com/test')

        store = root / 'updates'

        def stage(parts, tag='v0.4.0-beta.3'):
            def reader(url, limit):
                assert url.startswith('https://github.com/owner/repo/releases/download/')
                return parts[1] if url.endswith('.sig') else parts[0]

            return releases.stage(
                'owner/repo', tag, store=store, trust=trust, reader=reader, current_version='0.4.0-beta.2'
            )

        def no_download(*args):
            raise AssertionError('Same-version update reached the network')

        for tag in ('v0.4.0-beta.2', '0.4.0-beta.2'):
            try:
                releases.stage(
                    'owner/repo', tag, store=store, trust=trust, reader=no_download, current_version='0.4.0-beta.2'
                )
            except releases.UpdateError as error:
                assert 'already installed' in str(error)
            else:
                raise AssertionError('Same version was staged')
        assert not store.exists()
        assert not any(
            row['tag'] == 'v0.4.0-beta.3'
            for row in releases.versions('owner/repo', feed, current_version='0.4.0-beta.3')
        )

        package = bundle()
        chosen = stage(package)
        assert releases.load_state(store) == {'pending': chosen}
        path = root / 'runtime'
        path.mkdir()
        assert releases.verified_copy(store / chosen, path, trust) == 'v0.4.0-beta.3'
        assert (path / 'app/main.py').read_text() == 'fixture'
        invalid = ((package[0] + b'x', package[1]), bundle(abi='other'), bundle(unsafe=True))
        for parts in invalid:
            try:
                stage(parts)
            except releases.UpdateError:
                pass
            else:
                raise AssertionError('Unsafe update was staged')
            assert releases.load_state(store) == {'pending': chosen}
        try:
            stage(package, 'v0.4.0-beta.4')
        except releases.UpdateError:
            pass
        else:
            raise AssertionError('Wrong tagged release was staged')

    print('Marquee backup, safe restore, Stable/Beta feed and signed updates passed')


if __name__ == '__main__':
    main()
