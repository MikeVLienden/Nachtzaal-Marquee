"""Foreground-only SDL game controller navigation. Never evgrab or write system mappings."""

import ctypes as C, ctypes.util as U, time
from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtCore import QEvent, QCoreApplication


class Pads(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.handles = {}
        self.hold = {}
        self.active = True
        self.s = None
        name = U.find_library('SDL2-2.0') or U.find_library('SDL2')
        if not name:
            return
        try:
            s = C.CDLL(name)
            self.s = s
            s.SDL_GameControllerOpen.argtypes = [C.c_int]
            s.SDL_GameControllerOpen.restype = C.c_void_p
            s.SDL_GameControllerClose.argtypes = [C.c_void_p]
            s.SDL_GameControllerGetJoystick.argtypes = [C.c_void_p]
            s.SDL_GameControllerGetJoystick.restype = C.c_void_p
            s.SDL_JoystickInstanceID.argtypes = [C.c_void_p]
            s.SDL_JoystickInstanceID.restype = C.c_int32
            s.SDL_SetHint(b'SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS', b'0')
            if s.SDL_InitSubSystem(0x2000):
                self.s = None
                return
            for i in range(s.SDL_NumJoysticks()):
                self.open(i)
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(16)
        except (AttributeError, OSError):
            self.s = None

    def open(self, idx):
        if not self.s.SDL_IsGameController(idx):
            return
        p = self.s.SDL_GameControllerOpen(idx)
        if p:
            k = self.s.SDL_JoystickInstanceID(self.s.SDL_GameControllerGetJoystick(p))
            if k in self.handles:
                self.s.SDL_GameControllerClose(p)
            else:
                self.handles[k] = p

    def key(self, key):
        w = QGuiApplication.focusWindow()
        if self.active and w and w.isActive():
            for kind in (QEvent.KeyPress, QEvent.KeyRelease):
                QCoreApplication.sendEvent(w, QKeyEvent(kind, key, Qt.NoModifier))

    def tick(self):
        e = C.create_string_buffer(64)
        while self.s.SDL_PollEvent(C.byref(e)):
            raw = e.raw
            t = int.from_bytes(raw[:4], 'little')
            pid = int.from_bytes(raw[8:12], 'little', signed=True)
            if t == 0x653:
                self.open(pid)
            elif t == 0x654 and pid in self.handles:
                self.s.SDL_GameControllerClose(self.handles.pop(pid))
                self.hold = {k: v for k, v in self.hold.items() if k[0] != pid}
            elif t == 0x651:
                k = {
                    0: Qt.Key_Return,
                    1: Qt.Key_Back,
                    4: Qt.Key_Back,
                    5: Qt.Key_Home,
                    6: Qt.Key_Menu,
                    11: Qt.Key_Up,
                    12: Qt.Key_Down,
                    13: Qt.Key_Left,
                    14: Qt.Key_Right,
                }.get(raw[12])
                if k:
                    self.key(k)
                    if 11 <= raw[12] <= 14:
                        self.hold[(pid, raw[12] + 10)] = (k, time.monotonic() + 0.45)
            elif t == 0x652:
                self.hold.pop((pid, raw[12] + 10), None)
            elif t == 0x650 and raw[12] < 2:
                axis = raw[12]
                value = int.from_bytes(raw[16:18], 'little', signed=True)
                key = (pid, axis)
                old = self.hold.get(key)
                now = time.monotonic()
                if abs(value) < 10000:
                    self.hold.pop(key, None)
                elif abs(value) > 18000:
                    k = ((Qt.Key_Left, Qt.Key_Right) if axis == 0 else (Qt.Key_Up, Qt.Key_Down))[value > 0]
                    if old is None or old[0] != k:
                        self.key(k)
                        self.hold[key] = (k, now + 0.45)
        for key, (k, next_time) in list(self.hold.items()):
            if time.monotonic() > next_time:
                self.key(k)
                self.hold[key] = (k, time.monotonic() + 0.16)

    def close(self):
        if self.s:
            for p in self.handles.values():
                self.s.SDL_GameControllerClose(p)
            self.s.SDL_QuitSubSystem(0x2000)
