"""Ensure app error classifications and logs never reveal media account data."""

import contextlib
import errno
import io
import json
import socket
import ssl
import unittest
import urllib.error
from io import BytesIO

from app.diagnostics import failure_category, log_failure


class FailureDiagnosticsTest(unittest.TestCase):
    def test_categories(self):
        for error, expected in (
            (urllib.error.HTTPError('https://secret/', 401, 'token=private', {}, BytesIO()), ('http', 401)),
            (urllib.error.URLError(socket.gaierror('private-host')), ('dns', None)),
            (urllib.error.URLError(ssl.SSLError('private-host')), ('tls', None)),
            (TimeoutError('private-host'), ('timeout', None)),
            (ConnectionRefusedError('private-host'), ('network', None)),
            (OSError(errno.EHOSTUNREACH, 'private-host'), ('network', None)),
            (PermissionError('/private/account/config'), ('local', None)),
            (json.JSONDecodeError('private', 'private response', 0), ('response', None)),
            (ValueError('token=private'), ('internal', None)),
            (KeyError('token=private'), ('internal', None)),
            (TypeError('token=private'), ('internal', None)),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(failure_category(error), expected)
                if isinstance(error, urllib.error.HTTPError):
                    error.close()

    def test_log_keeps_coordinates_but_not_payload_or_full_path(self):
        log = io.StringIO()
        # A reviewed application frame belongs in the trace, but not its source
        # line, neighboring lines, arguments, or the full path to the checkout.
        fake_path = log_failure.__code__.co_filename.replace('diagnostics.py', 'mock_worker.py')
        worker = compile(
            "def remote_work():\n    raise KeyError('https://secret-host/?token=PRIVATE_TOKEN')\nremote_work()\n",
            fake_path,
            'exec',
        )
        with contextlib.redirect_stderr(log):
            try:
                exec(worker, {})
            except KeyError as error:
                log_failure('browse', error, provider='plex')
                log_failure('https://secret-host/', error, provider='PRIVATE_TOKEN')
        output = log.getvalue()
        self.assertIn('operation=browse provider=plex category=internal type=KeyError', output)
        self.assertIn('mock_worker.py:2:remote_work', output)
        self.assertIn('operation=operation provider=-', output)
        for private in ('secret-host', 'PRIVATE_TOKEN', 'raise KeyError', fake_path):
            self.assertNotIn(private, output)


if __name__ == '__main__':
    unittest.main()
