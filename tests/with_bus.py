"""Fresh test-only, local D-Bus. TCP loopback is useful in CI denying AF_UNIX sockets."""

import os, subprocess, sys, tempfile
from pathlib import Path


def main():
    addr = os.environ.get('MARQUEE_TEST_DBUS_ADDRESS', 'unix:tmpdir=/tmp')
    temp = tempfile.TemporaryDirectory()
    args = ['dbus-daemon', '--session']
    if addr.startswith('tcp:host=127.0.0.1,'):
        testcfg = Path(temp.name) / 'test.conf'
        testcfg.write_text(
            '<busconfig><type>session</type><listen>'
            + addr
            + '</listen><auth>DBUS_COOKIE_SHA1</auth><policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>'
        )
        args = ['dbus-daemon', '--config-file=' + str(testcfg)]
    with subprocess.Popen(
        args + ['--nofork', '--print-address=1', '--address=' + addr], stdout=subprocess.PIPE, text=True
    ) as db:
        try:
            address = db.stdout.readline().strip()
            if not address:
                return 2
            return subprocess.call(
                [sys.executable, *sys.argv[1:]], env={**os.environ, 'DBUS_SESSION_BUS_ADDRESS': address}
            )
        finally:
            db.terminate()


if __name__ == '__main__':
    raise SystemExit(main())
