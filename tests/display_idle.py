"""Run via tests/with_bus.py. No host configuration, screensaver or display is used."""

import json, os, subprocess, sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import Slot, QObject, ClassInfo, QCoreApplication
from PySide6.QtDBus import QDBusConnection

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.display_idle import DisplayIdle, NAME, PATHS


def service(path, log, delay):
    app = QCoreApplication([])

    def note(entry):
        with open(log, 'a') as f:
            f.write(json.dumps(entry) + '\n')

    @ClassInfo(**{'D-Bus Interface': NAME})
    class Stub(QObject):
        @Slot(str, str, result='uint')
        def Inhibit(self, name, why):
            note(['entered', name, why])
            time.sleep(float(delay))
            note(['acquire', 0xFED01234])
            return 0xFED01234

        @Slot('uint')
        def UnInhibit(self, cookie):
            note(['release', cookie])

    stub = Stub()
    b = QDBusConnection.sessionBus()
    assert b.registerService(NAME) and b.registerObject(path, stub, QDBusConnection.ExportAllSlots)
    print('ready', flush=True)
    return app.exec()


def wait(f, reason):
    until = time.monotonic() + 6
    while time.monotonic() < until:
        if f():
            return
        QCoreApplication.processEvents()
        time.sleep(0.01)
    raise AssertionError(reason)


def main():
    # Test wrapper sets an isolated address. Refuse to use an actual desktop bus.
    assert os.environ.get('MARQUEE_PRIVATE_TEST_BUS') == '1', 'use tests/with_bus.py in a private bus'
    app = QCoreApplication([])
    with tempfile.TemporaryDirectory() as temp:
        log = Path(temp) / 'calls'

        def calls():
            return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

        def count(k):
            return sum(e[0] == k for e in calls())

        for path in PATHS:
            log.write_text('')
            fake = subprocess.Popen(
                [sys.executable, __file__, '--service', path, str(log), '.16'], stdout=subprocess.PIPE, text=True
            )
            idle = DisplayIdle()
            try:
                assert fake.stdout.readline().strip() == 'ready'
                t = time.monotonic()
                idle.set_playing(True)
                idle.set_playing(True)
                assert time.monotonic() - t < 0.12
                wait(lambda: count('entered') == 1, 'acquisition')
                # Pause before the async acquire reply; the eventual cookie still must be released.
                idle.set_playing(False)
                wait(lambda: count('release') == 1, 'late reply after pause')
                idle.set_playing(True)
                wait(lambda: count('acquire') == 2, 'resumed')
                idle.set_playing(True)
                idle.close()
                wait(lambda: count('release') == 2, 'app exit cleanup')
                assert count('acquire') == count('release') == 2
                assert all(row[1:] == [0xFED01234] for row in calls() if row[0] == 'release')
                if path == PATHS[0]:
                    # Real production QML/Qt Multimedia: decode play, pause, Home/Blijf, exit, dummy game.
                    subprocess.run([sys.executable, str(ROOT / 'tests/tv_episode_search.py'), 'home'], check=True)
                    wait(lambda: count('release') == 3, 'real video release')
                    assert count('acquire') == 3 and count('release') == 3, calls()
            finally:
                idle.close()
                fake.terminate()
                fake.wait(3)
            print('PASS play/pause race, resume/close, unsigned cookie, path', path, flush=True)
        idle = DisplayIdle()
        idle.set_playing(True)
        time.sleep(0.2)
        idle.set_playing(False)
        idle.close()
        assert not idle.worker.is_alive()
        print('PASS missing desktop service; no UI failure')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--service':
        raise SystemExit(service(*sys.argv[2:]))
    main()
