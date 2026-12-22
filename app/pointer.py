"""Only changes this Qt application's cursor. Never hides the desktop or a game cursor."""

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QWindow
from shiboken6 import isValid


class TVPointer(QObject):
    def __init__(self, app, idle_ms=2300):
        super().__init__(app)
        self.app, self.hidden = app, False
        self.anchor = QCursor.pos()
        # Qt can recreate the Python wrapper of a QML-owned surface if we
        # only keep a weak reference; retain it until restoring its cursor.
        self._surface_cursors = {}
        self._closed = False
        self._refresh_queued = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(idle_ms)
        self.timer.timeout.connect(self.hide)
        app.installEventFilter(self)
        self.hide()

    def _hide_surface(self, window):
        if window not in self._surface_cursors:
            self._surface_cursors[window] = window.cursor()
        if window.cursor().shape() != Qt.BlankCursor:
            window.setCursor(QCursor(Qt.BlankCursor))

    def _restore_surfaces(self):
        for window, cursor in list(self._surface_cursors.items()):
            # A popup may have been destroyed while the pointer was hidden.
            try:
                if window.cursor().shape() == Qt.BlankCursor:
                    if cursor.shape() == Qt.ArrowCursor:
                        window.unsetCursor()
                    else:
                        window.setCursor(cursor)
            except RuntimeError:
                pass
        self._surface_cursors.clear()

    def _refresh_hidden(self):
        self._refresh_queued = False
        if self._closed or not self.hidden:
            return
        if QGuiApplication.overrideCursor() is not None and QGuiApplication.overrideCursor().shape() == Qt.BlankCursor:
            QGuiApplication.changeOverrideCursor(QCursor(Qt.BlankCursor))
        for window in list(self._surface_cursors):
            if not isValid(window):
                self._surface_cursors.pop(window, None)
        for window in self.app.topLevelWindows():
            if window.isVisible():
                self._hide_surface(window)

    def _schedule_refresh(self):
        if not self._refresh_queued:
            self._refresh_queued = True
            QTimer.singleShot(0, self._refresh_hidden)

    def hide(self):
        # Layout-only Qt Quick hover events are not evidence of pointer intent.
        self.app.setProperty('marqueeMouseActive', False)
        self.timer.stop()
        if not self.hidden:
            self.anchor = QCursor.pos()
            QGuiApplication.setOverrideCursor(QCursor(Qt.BlankCursor))
            self.hidden = True
        self._schedule_refresh()

    def reveal(self):
        self.app.setProperty('marqueeMouseActive', True)
        if self.hidden:
            self._restore_surfaces()
            QGuiApplication.restoreOverrideCursor()
            self.hidden = False
        self.timer.start()

    def eventFilter(self, obj, e):
        typ = e.type()
        if typ == QEvent.KeyPress:
            self.hide()
        elif (
            isinstance(obj, QWindow)
            and self.hidden
            and typ in (QEvent.Enter, QEvent.Show, QEvent.FocusIn, QEvent.WindowActivate, QEvent.PlatformSurface)
        ):
            # A just-created or newly focused Wayland surface can have no
            # pointer serial at the time setOverrideCursor was first called.
            # Reapply after Qt finishes that surface's activation.
            self._schedule_refresh()
        elif isinstance(obj, QWindow) and typ in (QEvent.MouseMove, QEvent.MouseButtonPress):
            if e.source() == Qt.MouseEventNotSynthesized:
                here = e.globalPosition().toPoint()
                if typ == QEvent.MouseButtonPress or (here - self.anchor).manhattanLength() >= 5:
                    self.anchor = here
                    self.reveal()
        return False

    def close(self):
        self._closed = True
        self.app.removeEventFilter(self)
        self.timer.stop()
        self._restore_surfaces()
        if self.hidden:
            QGuiApplication.restoreOverrideCursor()
            self.hidden = False
