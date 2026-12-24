"""Graceful shutdown of the standalone Film-OS image, never the WSL test host."""

import os
from pathlib import Path
import stat
import sys

BROKER = Path('/run/nachtzaal-power.sock')
BROKER_CLIENT = '/opt/nachtzaal/bin/power-request.py'
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

MARKER = Path('/etc/film-os/standalone')
MARKER_CONTENT = b'film-os-standalone-v1\n'
POWER_ARGS = ('--no-ask-password', 'poweroff')


def _trusted_marker(path):
    try:
        # Only the image builder can opt its system in; reject symlinks,
        # special files and user-writable markers.
        folder = path.parent.lstat()
        if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != 0 or folder.st_mode & 0o022:
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(f.fileno())
            return (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == 0
                and not info.st_mode & 0o022
                and info.st_size == len(MARKER_CONTENT)
                and f.read(len(MARKER_CONTENT) + 1) == MARKER_CONTENT
            )
    except OSError:
        return False


def image_power_command():
    if sys.platform != 'linux' or any(os.environ.get(k) for k in ('WSL_INTEROP', 'WSL_DISTRO_NAME')):
        return None
    if any(Path(p).exists() for p in ('/run/WSL', '/.dockerenv', '/run/.containerenv')):
        return None
    try:
        release = Path('/proc/sys/kernel/osrelease').read_text().lower()
        if 'microsoft' in release or 'wsl' in release:
            return None
        if Path('/proc/1/comm').read_text().strip() != 'systemd' or not _trusted_marker(MARKER):
            return None
    except OSError:
        return None
    return next(
        (p for p in ('/usr/bin/systemctl', '/bin/systemctl') if os.path.isfile(p) and os.access(p, os.X_OK)), None
    )


class FilmOSPower(QObject):
    message = Signal(str)
    accepted = Signal()

    def __init__(self, parent=None, *, get_command=image_power_command, process_factory=QProcess):
        super().__init__(parent)
        self._get_command = get_command
        self._process_factory = process_factory
        self._pending = None
        self.last_result = 'idle'
        self._submitted = False
        self._timed_out = False
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._timeout)

    def available(self):
        return bool(self._get_command())

    def broker_status(self):
        try:
            s = BROKER.lstat()
            return (
                'ready'
                if self.available() and stat.S_ISSOCK(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o007
                else 'missing'
            )
        except OSError:
            return 'missing'

    def request(self, action='poweroff'):
        if action not in ('poweroff', 'reboot'):
            return
        command = self._get_command()
        if not command:
            self.message.emit(self.tr('Uitschakelen kan alleen vanuit een opgestarte Nachtzaal-image.'))
            return
        if self._pending is not None or self._submitted:
            self.message.emit(self.tr('Afsluiten is al aangevraagd.'))
            return

        self.last_result = 'active'
        self._action = action
        process = self._process_factory(self)
        self._pending = process
        self._timed_out = False
        environment = QProcessEnvironment()
        environment.insert('PATH', '/usr/bin:/bin')
        environment.insert('LANG', 'C')
        process.setProcessEnvironment(environment)
        process.finished.connect(
            lambda code, status: self._finished(process, code == 0 and status == QProcess.ExitStatus.NormalExit, code)
        )
        process.errorOccurred.connect(
            lambda error: self._finished(process, False) if error == QProcess.ProcessError.FailedToStart else None
        )
        self._watchdog.start(8000)
        # No shell, sudo, forced shutdown, Windows command or fallback route.
        if command in ('/usr/bin/systemctl', '/bin/systemctl') and os.path.isfile(BROKER_CLIENT):
            process.start('/usr/bin/python3', ['-I', BROKER_CLIENT, action])
        else:
            self._finished(process, False, 2)

    def _finished(self, process, success, code=-1):
        if self._pending is not process:
            return
        self._watchdog.stop()
        self._pending = None
        if self._timed_out:
            # The request may already have reached systemd. Do not retry.
            self._submitted = True
        elif success:
            self._submitted = True
            self.last_result = 'accepted'
            self.accepted.emit()
            self.message.emit('Nachtzaal herstart.' if self._action == 'reboot' else self.tr('Nachtzaal sluit af.'))
        else:
            self.last_result = {2: 'missing', 3: 'denied', 5: 'uncertain'}.get(code, 'system')
            if code == 5:
                self._submitted = True
                self.message.emit(self.tr('Geen bevestiging van Nachtzaal. Het verzoek wordt niet opnieuw verstuurd.'))
            else:
                self.message.emit(
                    'Nachtzaal kon het systeem niet herstarten.'
                    if self._action == 'reboot'
                    else self.tr('Nachtzaal kon het systeem niet afsluiten.')
                )
        process.deleteLater()

    def _timeout(self):
        if self._pending is not None:
            self._timed_out = True
            self.last_result = 'uncertain'
            self.message.emit(self.tr('Geen bevestiging van Nachtzaal. Het verzoek wordt niet opnieuw verstuurd.'))
