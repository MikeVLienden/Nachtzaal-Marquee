"""Beta diagnostics must remain useful without serializing source data."""

from contextlib import redirect_stderr
from io import BytesIO, StringIO
import json
import os
import threading
import unittest
from unittest.mock import patch
import urllib.error

from app import beta_log
from app.core import Client
from app.diagnostics import log_failure


class BetaLogTest(unittest.TestCase):
    def setUp(self):
        for name, value in {
            '_window': None,
            '_count': 0,
            '_requests': 0,
            '_last': {},
            '_suppressed': {},
        }.items():
            self.enterContext(patch.object(beta_log, name, value))
        self.enterContext(patch.dict(os.environ, {'NACHTZAAL_BETA_LOGGING': '1'}))
        self.output = StringIO()
        self.enterContext(redirect_stderr(self.output))
        self.now = self.enterContext(patch.object(beta_log.time, 'monotonic', return_value=60))

    def records(self):
        return [
            json.loads(line.removeprefix('MarqueeBeta '))
            for line in self.output.getvalue().splitlines()
            if line.startswith('MarqueeBeta ')
        ]

    def test_explicit_opt_in(self):
        with patch.dict(os.environ, {'NACHTZAAL_BETA_LOGGING': 'true'}):
            self.assertFalse(beta_log.emit('app.start', mode='hades'))
        self.assertEqual(self.output.getvalue(), '')

    def test_rejects_private_values_and_keys(self):
        self.assertTrue(
            beta_log.emit(
                'playback.resolved',
                provider='plex',
                mode='hades',
                codec='hevc',
                range='Dolby Vision',
                width=3840,
                height=2160,
                cadence='23.976',
                ms=150,
                http=200,
                token='NEVER_LOG',
                url='http://private-host/NEVER_LOG',
                title='NEVER_LOG',
            )
        )
        self.assertTrue(beta_log.emit('ui.browse', section='other-secret-NEVER_LOG'))
        self.assertFalse(beta_log.emit('some title NEVER_LOG'))
        self.assertTrue(beta_log.emit('provider.request', provider='NEVER_LOG', operation='library', http=True, ms=-1))
        self.assertEqual(
            self.records()[0],
            {
                'v': 1,
                'event': 'playback.resolved',
                'provider': 'plex',
                'mode': 'hades',
                'codec': 'hevc',
                'range': 'Dolby Vision',
                'width': 3840,
                'height': 2160,
                'cadence': '23.976',
                'ms': 150,
            },
        )
        self.assertNotIn('NEVER_LOG', self.output.getvalue())
        self.assertNotIn('private-host', self.output.getvalue())
        self.assertEqual(self.records()[1], {'v': 1, 'event': 'ui.browse'})
        self.assertEqual(self.records()[2], {'v': 1, 'event': 'provider.request', 'operation': 'library'})

    def test_actual_client_keeps_request_data_out_of_logs(self):
        client = Client('http://127.0.0.1:8096', uid='PRIVATE_USER', token='PRIVATE_TOKEN')
        response = type('Response', (), {'status': 206})()
        first = []

        def opener(request, timeout):
            first.append(request.full_url)
            return response

        client.open = opener
        result = client.request('/Videos/PRIVATE_MEDIA/stream', params={'token': 'PRIVATE_QUERY'})
        self.assertIs(result, response)
        self.assertIn('PRIVATE_QUERY', first[0])
        problem = urllib.error.HTTPError('http://127.0.0.1:8096/PRIVATE_URL', 403, 'PRIVATE_REASON', {}, BytesIO())

        def denied(*args, **kwargs):
            raise problem

        client.open = denied
        with self.assertRaises(urllib.error.HTTPError) as error:
            client.request('/Items/PRIVATE_MEDIA')
        self.assertIs(error.exception, problem)
        log_failure('browse', problem, provider='jellyfin')
        problem.close()
        records = self.records()
        self.assertEqual([x['event'] for x in records], ['provider.request', 'provider.request', 'app.failure'])
        self.assertEqual(
            [(x['operation'], x['http']) for x in records], [('stream', 206), ('library', 403), ('browse', 403)]
        )
        self.assertNotIn('PRIVATE_', self.output.getvalue())
        self.assertNotIn('127.0.0.1', self.output.getvalue())

    def test_logger_handles_missing_stderr_and_malformed_telemetry_fields(self):
        with patch.object(beta_log.sys, 'stderr', None):
            self.assertFalse(beta_log.emit('app.start', mode='hades'))
            log_failure('browse', ValueError('PRIVATE'))
        self.assertEqual(beta_log.request_operation(123), 'other')
        self.assertEqual(beta_log.cadence_label('PRIVATE'), 'unknown')
        self.assertEqual(beta_log.cadence_label(float('nan')), 'unknown')
        self.assertEqual(beta_log.cadence_label(float('inf')), 'unknown')
        self.assertEqual(beta_log.cadence_label(-1), 'variable')
        self.assertEqual(beta_log.cadence_label(24000 / 1001), '23.976')

    def test_sanitized_trace_is_not_sampled_with_beta_records(self):
        for private in ('PRIVATE_A', 'PRIVATE_B'):
            try:
                raise KeyError(private)
            except KeyError as error:
                log_failure('browse', error, provider='plex')
        with patch.object(beta_log, '_count', beta_log._MAX_LINES):
            log_failure('progress', OSError('PRIVATE_C'), provider='plex')
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.output.getvalue().count('MarqueeError '), 3)
        self.assertNotIn('PRIVATE_', self.output.getvalue())

    def test_clock_is_sampled_in_acquisition_order_at_window_boundary(self):
        before_acquire = threading.Event()
        enter_late = threading.Event()
        mutex = threading.Lock()
        owned = threading.local()

        class TestLock:
            def __enter__(self):
                if threading.current_thread().name == 'before-boundary':
                    before_acquire.set()
                    if not enter_late.wait(1):
                        raise RuntimeError('test did not release waiting thread')
                mutex.acquire()
                owned.held = True

            def __exit__(self, *exc):
                owned.held = False
                mutex.release()

        def timestamp():
            if threading.current_thread().name == 'before-boundary' and not getattr(owned, 'held', False):
                return 119.99
            return 120.01

        with (
            patch.object(beta_log, '_lock', TestLock()),
            patch.object(beta_log.time, 'monotonic', side_effect=timestamp),
        ):
            earlier = threading.Thread(
                target=beta_log.emit, args=('ui.browse',), kwargs={'section': 'films'}, name='before-boundary'
            )
            earlier.start()
            try:
                self.assertTrue(before_acquire.wait(1))
                beta_log.emit('ui.browse', section='series')
            finally:
                enter_late.set()
                earlier.join(1)
            self.assertFalse(earlier.is_alive())
            self.assertEqual(beta_log._window, 2)
            self.assertEqual(beta_log._count, 2)

    def test_suppression_only_identities_expire_and_evict(self):
        def request(operation):
            return beta_log.emit('provider.request', provider='plex', operation=operation, result='ok')

        with patch.object(beta_log, '_MAX_KEYS', 2), patch.object(beta_log, '_MAX_REQUESTS', 0):
            self.assertFalse(request('library'))
            self.assertFalse(request('search'))
            self.assertFalse(request('stream'))
            self.assertNotIn(('provider.request', 'plex', 'library', 'ok'), beta_log._suppressed)
            self.assertEqual(len(beta_log._suppressed), 2)
            self.assertEqual(beta_log._last, {})
            self.now.return_value = 240
            self.assertFalse(request('account'))
            self.assertEqual(set(beta_log._suppressed), {('provider.request', 'plex', 'account', 'ok')})
        self.assertTrue(request('account'))
        self.assertEqual(self.records()[-1]['suppressed'], 1)

    def test_film_os_mode_uses_the_same_capability_as_decode(self):
        from PySide6.QtCore import QCoreApplication

        from app.film_os_player import FilmOSPlayer

        application = QCoreApplication.instance() or QCoreApplication([])
        with patch('app.film_os_player._hades_presentation', return_value=True) as presentation:
            player = FilmOSPlayer('/tmp/nz-telemetry-test.sock', application, standalone_image=False)
            self.assertTrue(player.hadesPresentation)
            self.assertFalse(player.native_dolby_vision)
            self.assertEqual(player.beta_mode, 'film-os')
            presentation.assert_called_once_with()
        with (
            patch('app.film_os_player._hades_presentation', return_value=True),
            patch('app.film_os_player.native_dolby_vision_available', return_value=True) as available,
        ):
            player = FilmOSPlayer('/tmp/nz-telemetry-test.sock', application, standalone_image=True)
            self.assertTrue(player.native_dolby_vision)
            self.assertEqual(player.beta_mode, 'hades')
            available.assert_called_once_with(True, player)

    def test_rate_limit_retains_activity_count_and_reserves_ui_budget(self):
        for _ in range(10):
            beta_log.emit('provider.request', provider='plex', operation='artwork', result='ok', http=200, ms=50)
        self.assertEqual(len(self.records()), 1)
        self.now.return_value = 75
        beta_log.emit('provider.request', provider='plex', operation='artwork', result='ok')
        self.assertEqual(self.records()[-1]['suppressed'], 9)
        for provider in beta_log._ENUMS['provider']:
            for operation in beta_log._ENUMS['operation']:
                for result in ('ok', 'timeout'):
                    beta_log.emit('provider.request', provider=provider, operation=operation, result=result)
        self.assertEqual(len(self.records()), beta_log._MAX_REQUESTS)
        self.assertTrue(beta_log.emit('player.state', mode='hades', state='playing', status='ready'))
        self.assertLessEqual(len(beta_log._suppressed), beta_log._MAX_KEYS)
        self.now.return_value = 120
        self.assertTrue(beta_log.emit('ui.browse', section='films'))


if __name__ == '__main__':
    unittest.main()
