"""Portable passwordless backup (with legacy encrypted restore) of Marquee's user settings on Nachtzaal."""

import ctypes
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .core import account_session, load_session, save_session
from .i18n import UserMessage

PROFILE = ('preferences.json', 'plex.json', 'session.json', 'hdmi-audio.json')
NAME = 'nachtzaal-backup.nzb'
MAGIC = b'Nachtzaal configuration v1\n'
PLAIN_MAGIC = b'Nachtzaal configuration v2\n'
LIMIT = 512 * 1024
ROUNDS = 600_000
LOCATION = Path('/run/nachtzaal-backups')
LABEL_FILE = Path('/run/nachtzaal-backup-label')
BAD = 'Verkeerd wachtwoord of ongeldige back-up.'
INVALID = 'Ongeldige of beschadigde back-up.'


class LegacyPasswordRequired(UserMessage):
    def __init__(self):
        super().__init__('Deze oudere back-up is versleuteld. Vul het oorspronkelijke wachtwoord in.')


def password_bytes(password):
    value = password.encode('utf-8')
    if not value:
        raise UserMessage('Vul een wachtwoord in.')
    if len(value) > 1023 or any(c in value for c in (b'\x00', b'\r', b'\n')):
        raise UserMessage('Dit wachtwoord kan niet worden verwerkt.')
    return value


def crypt(data, password, *, decrypt=False):
    with os.fdopen(os.memfd_create('nz-backup-pass'), 'w+b') as pipe:
        pipe.write(password + b'\n')
        pipe.seek(0)
        cmd = [
            '/usr/bin/openssl',
            'enc',
            '-aes-256-cbc',
            '-salt',
            '-pbkdf2',
            '-iter',
            str(ROUNDS),
            '-md',
            'sha256',
            '-pass',
            f'fd:{pipe.fileno()}',
        ]
        if decrypt:
            cmd.append('-d')
        return subprocess.run(
            cmd, input=data, capture_output=True, check=True, pass_fds=(pipe.fileno(),), timeout=15
        ).stdout


def authenticate(payload, password, salt):
    key = hashlib.pbkdf2_hmac('sha256', password, b'NZ settings v1\0' + salt, ROUNDS)
    return hmac.digest(key, payload, 'sha256')


def encode(settings, password=''):
    # Only callers explicitly requesting the old format use password encryption.
    # A v2 checksum detects accidental corruption, not deliberate manipulation.
    body = json.dumps(settings, allow_nan=False).encode()
    if len(body) > LIMIT - 1024:
        raise UserMessage('De configuratie is te groot voor een back-up.')
    if not password:
        if all(value is None for value in settings.values()):
            raise UserMessage(INVALID)
        payload = PLAIN_MAGIC + body
        return payload + hashlib.sha256(payload).digest()
    secret = password_bytes(password)
    salt = secrets.token_bytes(32)
    payload = MAGIC + salt + crypt(body, secret)
    return payload + authenticate(payload, secret, salt)


def decode(blob, password=''):
    legacy = blob.startswith(MAGIC)
    try:
        if legacy:
            if not len(MAGIC) + 32 + 32 + 32 <= len(blob) <= LIMIT:
                raise ValueError
            if not password:
                raise LegacyPasswordRequired()
            secret = password_bytes(password)
            payload, tag = blob[:-32], blob[-32:]
            offset = len(MAGIC)
            if not hmac.compare_digest(authenticate(payload, secret, payload[offset : offset + 32]), tag):
                raise ValueError
            body = crypt(payload[offset + 32 :], secret, decrypt=True)
        else:
            if not blob.startswith(PLAIN_MAGIC) or not len(PLAIN_MAGIC) + 32 < len(blob) <= LIMIT:
                raise ValueError
            if password:
                # The file changed between legacy-format detection and retry.
                raise ValueError
            payload, digest = blob[:-32], blob[-32:]
            if not hmac.compare_digest(hashlib.sha256(payload).digest(), digest):
                raise ValueError
            body = payload[len(PLAIN_MAGIC) :]
        values = json.loads(body)
        if not isinstance(values, dict) or set(values) != set(PROFILE):
            raise ValueError
        if not legacy and all(value is None for value in values.values()):
            raise ValueError
        for key, value in values.items():
            if value is not None and not isinstance(value, dict):
                raise ValueError
            if key in ('plex.json', 'session.json') and value:
                account_session(value, 'plex' if key == 'plex.json' else 'jellyfin')
        return values
    except LegacyPasswordRequired:
        raise
    except (ValueError, TypeError, RecursionError, AttributeError, subprocess.SubprocessError, UserMessage):
        raise UserMessage(BAD if legacy else INVALID) from None


def partition_name():
    try:
        label = LABEL_FILE.read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        label = 'NZLOGS' if LOCATION.is_mount() else 'Backup'
    return 'NZLOGS' if label == 'NZLOGS' else 'Backup'


def fat32():
    if not LOCATION.is_mount():
        raise UserMessage('De partitie %1 is niet beschikbaar.', partition_name())
    return LOCATION / NAME


def snapshot(profile):
    result = {}
    for key in PROFILE:
        path = profile / key
        try:
            st = path.lstat()
        except FileNotFoundError:
            result[key] = None
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_size > LIMIT or st.st_mode & 0o077:
            raise UserMessage('Een configuratiebestand kan niet veilig worden gelezen.')
        result[key] = load_session(path)
    return result


def export(profile, password='', *, output=None):
    output = output or fat32()
    blob = encode(snapshot(profile), password)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False, prefix='.nz-backup-') as file:
        tmp = Path(file.name)
        try:
            file.write(blob)
            file.flush()
            os.fsync(file.fileno())
            os.replace(tmp, output)
            sync_dir(output.parent)
        finally:
            tmp.unlink(missing_ok=True)


def read(password='', *, source=None):
    source = source or fat32()
    try:
        with source.open('rb') as file:
            blob = file.read(LIMIT + 1)
    except FileNotFoundError:
        raise UserMessage('Zet nachtzaal-backup.nzb eerst op de partitie %1.', partition_name()) from None
    return decode(blob, password)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore(profile, settings):
    """Replace the complete allowlisted snapshot atomically, retaining unrelated settings."""
    parent = profile.parent
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    profile.mkdir(mode=0o700, exist_ok=True)
    if profile.is_symlink() or profile.stat().st_uid != os.getuid():
        raise UserMessage('De configuratiemap kan niet veilig worden geopend.')
    parent = parent.resolve()
    lock = os.open(parent / '.marquee-restore.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    with os.fdopen(lock, 'wb') as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=parent, prefix='.marquee-restore-') as work:
            staged = Path(work) / 'profile'

            def ignore(folder, names):
                if Path(folder) != profile:
                    return []
                return [
                    n
                    for n in names
                    if n in PROFILE or (n.startswith(('catalog-', 'metadata-')) and n.endswith('.json'))
                ]

            shutil.copytree(profile, staged, symlinks=True, copy_function=os.link, ignore=ignore)
            staged.chmod(0o700)
            for key in PROFILE:
                if settings[key] is not None:
                    save_session(staged / key, settings[key])
            sync_dir(staged)
            sync_dir(staged.parent)
            exchange = ctypes.CDLL(None, use_errno=True).renameat2
            exchange.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            exchange.restype = ctypes.c_int
            if exchange(-100, os.fsencode(profile), -100, os.fsencode(staged), 2):
                raise OSError(ctypes.get_errno(), 'configuration swap failed')
            sync_dir(parent)
