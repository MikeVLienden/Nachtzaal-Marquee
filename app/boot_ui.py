"""Show static branding until the standalone interface paints."""

import sys
from pathlib import Path
from PySide6.QtCore import QEventLoop, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine


def main():
    args = Path('/proc/cmdline').read_text().split()
    if 'nachtzaal.verbose=1' in args or 'nosplash' in args:
        from .main import main as start

        return start()
    app = QGuiApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    engine = QQmlApplicationEngine()
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / 'qml' / 'BootSplash.qml')))
    if not engine.rootObjects():
        from .main import main as start

        app.setQuitOnLastWindowClosed(True)
        return start(app)
    splash = engine.rootObjects()[0]
    frame = QEventLoop()

    def first_frame():
        splash.frameSwapped.disconnect(first_frame)
        frame.quit()

    splash.frameSwapped.connect(first_frame, Qt.QueuedConnection)
    QTimer.singleShot(1200, frame.quit)
    frame.exec()

    def dismiss():
        if splash.isVisible():
            splash.hide()
        app.setQuitOnLastWindowClosed(True)

    from .main import main as start

    try:
        # A first application frame ends the splash without an artificial pause.
        return start(app, dismiss)
    finally:
        splash.hide()


if __name__ == '__main__':
    sys.exit(main())
