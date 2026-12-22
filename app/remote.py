"""Commands exported only on the current graphical user's D-Bus session."""

from PySide6.QtCore import Slot, ClassInfo, QObject, Signal
from PySide6.QtDBus import QDBusConnection
import unicodedata


@ClassInfo(**{'D-Bus Interface': 'nl.tapvaro.Marquee'})
class Receiver(QObject):
    requested = Signal()
    searchRequested = Signal(str)

    @Slot(result=bool)
    def RequestReturn(self):
        self.requested.emit()
        return True

    @Slot(str, result=bool)
    def Search(self, text):
        # No shell, browser, transcript logging, external search or arbitrary URI handling.
        if len(text) > 256 or any(unicodedata.category(c) in ('Cc', 'Cs') for c in text):
            return False
        text = text.strip()
        if not text:
            return False
        self.searchRequested.emit(text)
        return True

    @Slot(result=bool)
    def IsPlaying(self):
        # Paused native playback also owns the Play/Pause key.
        return bool(self.parent().mediaScreenActive)

    def register(self):
        b = QDBusConnection.sessionBus()
        if not b.isConnected() or not b.registerService('nl.tapvaro.Marquee'):
            return False
        return b.registerObject('/Marquee', self, QDBusConnection.ExportAllSlots)
