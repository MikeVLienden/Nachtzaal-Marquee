"""Use installed host apps in place. Optional per-user argv arrays allow known wrappers."""

from pathlib import Path
import json, shutil, subprocess, os, stat
from .i18n import UserMessage

APPS = {
    'plex': ('tv.plex.PlexHTPC',),
    'jellyfin': (
        'org.jellyfin.JellyfinDesktop',
        'com.github.iwalton3.jellyfin-media-player',
    ),
}


def validate_argv(a):
    if not isinstance(a, list) or not a or not all(isinstance(s, str) and s and '\x00' not in s for s in a):
        raise UserMessage('Ongeldige opdracht; verwacht een lijst met programma en argumenten.')
    a = [str(Path(s).expanduser()) if s.startswith('~/') else s for s in a]
    if not shutil.which(a[0]):
        raise UserMessage('Het ingestelde programma is niet gevonden.')
    return a


def resolve(app, cfg):
    if app not in APPS:
        raise UserMessage('Onbekende applicatie.')
    if cfg.exists():
        if cfg.is_symlink() or cfg.stat().st_mode & 0o022:
            raise UserMessage('Onveilige schrijfrechten van apps.json.')
        custom = json.loads(cfg.read_text()).get('commands', {})
        if app in custom:
            return validate_argv(custom[app])
    if shutil.which('flatpak'):
        for appid in APPS[app]:
            if (
                subprocess.run(
                    ['flatpak', 'info', appid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4
                ).returncode
                == 0
            ):
                return ['flatpak', 'run', appid]
    raise UserMessage('Deze app is niet geïnstalleerd of de bestaande snelkoppeling is nog niet ingesteld.')


def focus_command(cfg):
    """No built-in system hook. Accept a static, local, owner-private preset only."""
    try:
        fd = os.open(cfg, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise ValueError('focusCommand vereist een privé apps.json (0600).')
        data = f.read(65537)
        if len(data) > 65536:
            raise ValueError('apps.json is te groot.')
        conf = json.loads(data)
        if not isinstance(conf, dict):
            raise ValueError('Ongeldige apps.json.')
        raw = conf.get('focusCommand')
        if raw is None:
            return None
        argv = validate_argv(raw)
        if not os.path.isabs(argv[0]):
            raise ValueError('focusCommand vereist een absoluut programmapad.')
        return argv
