"""Handle consumer remote keys delivered to the Marquee Qt window, never system-wide."""

from PySide6.QtCore import QEvent, QObject, Qt

_KEYS = (
    'Key_Back',
    'Key_Cancel',
    'Key_Exit',
    'Key_Stop',
    'Key_MediaStop',
    'Key_MediaPlay',
    'Key_MediaPause',
    'Key_MediaTogglePlayPause',
    'Key_MediaNext',
    'Key_MediaPrevious',
)
BACK = Qt.Key.Key_Back
PASS_THROUGH = {
    getattr(Qt.Key, n): BACK if n in ('Key_Cancel', 'Key_Exit') else getattr(Qt.Key, n)
    for n in _KEYS
    if hasattr(Qt.Key, n)
}


class RemoteKeys(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is not self.window:
            return False
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.BackButton:
            if self.window.remoteSpecial(int(BACK), False):
                event.accept()
                return True
            return False
        if event.type() != QEvent.Type.KeyPress:
            return False
        key = event.key()
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if key == Qt.Key.Key_Left and mods == Qt.KeyboardModifier.AltModifier:
            key = BACK
        elif mods == Qt.KeyboardModifier.NoModifier and key in PASS_THROUGH:
            key = PASS_THROUGH[key]
        else:
            return False
        if self.window.remoteSpecial(int(key), event.isAutoRepeat()):
            event.accept()
            return True
        return False
