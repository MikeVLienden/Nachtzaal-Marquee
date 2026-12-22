"""Session-only display inhibition for active video. Never change host power settings."""

import threading
import uuid
from PySide6.QtCore import QMetaObject, Q_ARG, Qt
from PySide6.QtDBus import QDBus, QDBusConnection, QDBusInterface, QDBusMessage

NAME = 'org.freedesktop.ScreenSaver'
PATHS = ('/org/freedesktop/ScreenSaver', '/ScreenSaver')
UNKNOWN = {'org.freedesktop.DBus.Error.' + e for e in ('UnknownObject', 'UnknownMethod', 'UnknownInterface')}


class DisplayIdle:
    """One bounded worker, no blocking calls or retry storms on the player thread."""

    def __init__(self):
        self.cv = threading.Condition()
        self.wanted = self.closed = False
        self.version = 0
        self.worker = None

    def set_playing(self, active):
        with self.cv:
            if self.closed or self.wanted == bool(active):
                return
            self.wanted = bool(active)
            self.version += 1
            if self.wanted and self.worker is None:
                self.worker = threading.Thread(target=self._run, name='Marquee-display', daemon=True)
                self.worker.start()
            self.cv.notify_all()

    def close(self):
        with self.cv:
            self.closed = True
            self.wanted = False
            self.cv.notify_all()
        # On orderly exit let the worker send UnInhibit. No indefinite GUI wait.
        # On crash/slow desktop the private bus owner disappears with this process.
        if self.worker:
            self.worker.join(0.25)

    def _run(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.closed or self.wanted)
                if self.closed:
                    return
                version = self.version
            try:
                self._lease(version)
            except RuntimeError:
                pass  # Qt/session may be shutting down
            with self.cv:
                # Missing service? Retry at most once per minute during uninterrupted playback.
                self.cv.wait_for(lambda: self.closed or self.version != version, timeout=60)

    def _lease(self, version):
        # A separate bus owner gives the desktop reliable cleanup even if a reply is
        # lost, the process is killed, or a stale cookie cannot be explicitly released.
        name = 'marquee-display-' + uuid.uuid4().hex
        bus = QDBusConnection.connectToBus(QDBusConnection.SessionBus, name)
        try:
            if not bus.isConnected():
                return
            query = QDBusMessage.createMethodCall(
                'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner'
            )
            query.setArguments([NAME])
            ownerReply = bus.call(query, QDBus.Block, 1500)
            if ownerReply.signature() != 's' or ownerReply.type() != QDBusMessage.ReplyMessage:
                return
            owner = ownerReply.arguments()[0]
            if not owner.startswith(':'):
                return
            for path in PATHS:
                msg = QDBusMessage.createMethodCall(owner, path, NAME, 'Inhibit')
                msg.setAutoStartService(False)
                msg.setArguments(['Marquee', 'Video afspelen'])
                reply = bus.call(msg, QDBus.Block, 1500)
                if reply.type() == QDBusMessage.ErrorMessage and reply.errorName() in UNKNOWN:
                    continue
                args = reply.arguments()
                if reply.type() != QDBusMessage.ReplyMessage or reply.signature() != 'u' or len(args) != 1:
                    return
                cookie = args[0]
                with self.cv:
                    self.cv.wait_for(lambda: self.closed or self.version != version)
                # The Python int otherwise becomes 'i' or 'x', but UnInhibit requires 'u'.
                # Address the original service owner, never a restarted service's cookie.
                api = QDBusInterface(owner, path, NAME, bus)
                api.setTimeout(1500)
                if api.isValid():
                    QMetaObject.invokeMethod(api, 'UnInhibit', Qt.DirectConnection, Q_ARG('uint', cookie))
                del api
                return
        finally:
            QDBusConnection.disconnectFromBus(name)
