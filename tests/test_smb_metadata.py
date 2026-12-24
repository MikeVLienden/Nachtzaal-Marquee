"""Offline regression fixtures; never use real API keys, titles, or network."""

import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from app.smb_metadata import MAX_NFO, MAX_REPLY, OMDB_ENDPOINT, SCAN_REQUESTS, OmdbMetadata, local_metadata


def row(**overrides):
    data = {'id': 's_fixture', 'type': 'Movie', 'title': 'Synthetic Fixture', 'year': 2001, 'scores': {}, 'guids': []}
    data.update(overrides)
    return data


def reply(**kwargs):
    data = {
        'Response': 'True',
        'Title': 'Synthetic Fixture',
        'Year': '2001',
        'Type': 'movie',
        'imdbID': 'tt9000001',
        'Plot': 'A dummy overview.',
        'Genre': 'Drama, Mystery',
        'imdbRating': '7.5',
        'Ratings': [{'Source': 'Rotten Tomatoes', 'Value': '85%'}],
    }
    data.update(kwargs)
    return data


class FakeResponse(io.BytesIO):
    def __init__(self, value, url):
        super().__init__(value if isinstance(value, bytes) else json.dumps(value).encode())
        self.url = url

    def geturl(self):
        return self.url


class MetadataTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'omdb.json'
        self.requests = []
        self.payload = reply()

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return FakeResponse(self.payload, request.full_url)

    def client(self, key='00000000', **kwargs):
        return OmdbMetadata(key, self.path, opener=self.open, **kwargs)

    def test_nfo_explicit_sources(self):
        data = local_metadata(
            b"""<movie><title>Fixture</title><year>2001</year><plot>Mock plot</plot>
            <genre>Drama</genre><genre>Drama</genre>
            <uniqueid type="imdb">tt9000001</uniqueid><uniqueid type="tmdb">123</uniqueid>
            <uniqueid type="unsupported">http://untrusted.invalid</uniqueid>
            <ratings>
              <rating name="imdb" max="10"><value>7.5</value></rating>
              <rating name="tomatometer" max="100"><value>60</value></rating>
              <rating name="popcornmeter" max="100"><value>99</value></rating>
              <rating name="tvdb" max="10"><value>6.5</value></rating>
              <rating name="rottentomatoes" max="100"><value>70</value></rating>
              <rating name="themoviedb" max="10"><value>8.3</value></rating>
            </ratings></movie>""",
            'Movie',
        )
        self.assertEqual(data['guids'], ['imdb://tt9000001', 'tmdb://123'])
        self.assertEqual(data['genres'], ['Drama'])
        self.assertEqual(
            data['scores'],
            {
                'IMDb': '7.5',
                'RT critici': '60%',
                'RT publiek': '99%',
                'TVDb': '6.5',
                'Rotten Tomatoes': '70%',
                'TMDb': '8.3',
            },
        )
        self.assertEqual(data['year'], 2001)
        self.assertEqual(data['overview'], 'Mock plot')

    def test_nfo_invalid_xml_untrusted_urls_and_rating_numbers(self):
        self.assertEqual(
            local_metadata(b'<!DOCTYPE movie [<!ENTITY x SYSTEM "file:///etc/passwd">]><movie>&x;</movie>', 'Movie'), {}
        )
        self.assertEqual(local_metadata(b'<movie>' + b'x' * MAX_NFO, 'Movie'), {})
        self.assertEqual(local_metadata(b'<movie/>', 'Series'), {})
        self.assertEqual(local_metadata(b'<movie>not closed', 'Movie'), {})
        self.assertEqual(
            local_metadata(
                b'<movie><uniqueid type="imdb">tt9000001</uniqueid><uniqueid type="imdb">tt9000002</uniqueid><ratings><rating name="imdb" max="10"><value>nan</value></rating><rating name="tomatometer" max="100"><value>101</value></rating></ratings><criticrating>95</criticrating><thumb>http://untrusted.invalid</thumb></movie>',
                'Movie',
            ),
            {},
        )

    def test_explicit_opt_in_and_query_fields(self):
        original = row(smb_password='fixture_secret', path='smb://host/share/fixture.mkv')
        self.assertEqual(self.client('').enrich(original), original)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.client().enrich(row(year=0)), row(year=0))
        self.assertEqual(self.requests, [])
        result = self.client().enrich(original)
        self.assertEqual(result['scores'], {'IMDb': '7.5', 'Rotten Tomatoes (OMDb)': '85%'})
        self.assertNotIn('RT publiek', result['scores'])
        self.assertNotIn('RT critici', result['scores'])
        request, timeout = self.requests[0]
        self.assertEqual(request.full_url.split('?')[0], OMDB_ENDPOINT)
        self.assertEqual(
            parse_qs(urlsplit(request.full_url).query),
            {
                't': ['Synthetic Fixture'],
                'y': ['2001'],
                'type': ['movie'],
                'apikey': ['00000000'],
                'r': ['json'],
                'plot': ['short'],
            },
        )
        self.assertLessEqual(timeout, 4)
        self.assertNotIn('fixture_secret', self.path.read_text())
        self.assertNotIn('00000000', self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertEqual(self.client().enrich(original), result)
        self.assertEqual(len(self.requests), 1)

    def test_id_first_and_local_fields_win(self):
        original = row(
            guids=['imdb://tt9000001', 'tmdb://333'],
            overview='local plot',
            title='Translated fixture',
            year=0,
            scores={'IMDb': '9.0', 'RT publiek': '10%'},
        )
        result = self.client().enrich(original)
        self.assertEqual(result['overview'], 'local plot')
        self.assertEqual(result['title'], 'Translated fixture')
        self.assertEqual(result['year'], 2001)
        self.assertEqual(result['scores']['IMDb'], '9.0')
        self.assertEqual(result['scores']['RT publiek'], '10%')
        self.assertEqual(result['guids'], original['guids'])
        q = parse_qs(urlsplit(self.requests[0][0].full_url).query)
        self.assertEqual(q['i'], ['tt9000001'])
        self.assertNotIn('t', q)
        self.assertNotIn('y', q)

    def test_wrong_title_year_type_and_id_are_ignored(self):
        for index, wrong in enumerate(
            ({'Title': 'Unexpected'}, {'Year': '1999'}, {'Type': 'series'}, {'imdbID': 'not-valid'})
        ):
            with self.subTest(wrong=wrong):
                self.path = Path(self.temp.name) / f'omdb-{index}.json'
                self.payload = reply(**wrong)
                self.assertEqual(self.client().enrich(row()), row())
        self.path = Path(self.temp.name) / 'id.json'
        self.payload = reply(imdbID='tt9000002')
        requested = row(guids=['imdb://tt9000001'])
        self.assertEqual(self.client().enrich(requested), requested)

    def test_episode_not_queried_and_series_requires_type(self):
        self.assertEqual(self.client().enrich(row(type='Episode')), row(type='Episode'))
        self.assertFalse(self.requests)
        self.payload = reply(Type='series', Year='2001-2008')
        result = self.client().enrich(row(type='Series'))
        self.assertEqual(result['guids'], ['imdb://tt9000001'])

    def test_bad_key_no_retry_no_leak(self):
        self.payload = {'Response': 'False', 'Error': 'SECRET echo'}
        c = self.client()
        with patch('app.smb_metadata.beta_log.emit') as emit:
            original = row()
            self.assertEqual(c.enrich(original), original)
            self.assertEqual(c.enrich(row(title='Another Fixture')), row(title='Another Fixture'))
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('SECRET', repr(emit.call_args_list))
        self.assertNotIn('Synthetic Fixture', repr(emit.call_args_list))
        self.assertNotIn('00000000', repr(emit.call_args_list))
        self.assertEqual(emit.call_args.kwargs['result'], 'response')
        self.assertFalse(self.path.exists())

    def test_network_failure_redirect_and_oversize(self):
        def fail(*args, **kwargs):
            raise OSError('secret key and URL')

        def redirected(*args, **kwargs):
            return FakeResponse(reply(), 'https://untrusted.invalid/')

        for opener in (fail, redirected):
            c = OmdbMetadata('00000000', self.path, opener=opener)
            self.assertEqual(c.enrich(row()), row())
            self.assertFalse(self.path.exists())
        self.payload = b'X' * (MAX_REPLY + 1)
        self.assertEqual(self.client().enrich(row()), row())

    def test_discard_during_network_cannot_recreate_cache(self):
        client = None

        def in_flight(request, timeout):
            client.discard()
            return FakeResponse(reply(), request.full_url)

        client = OmdbMetadata('00000000', self.path, opener=in_flight)
        self.assertEqual(client.enrich(row()), row())
        self.assertFalse(self.path.exists())
        self.assertEqual(client.enrich(row()), row())

    def test_queued_requests_do_not_send_after_opt_out(self):
        begun, release, queued = threading.Event(), threading.Event(), threading.Event()
        calls, outcomes = [], []

        def block(request, timeout):
            calls.append(request)
            begun.set()
            assert release.wait(5)
            return FakeResponse(reply(), request.full_url)

        client = OmdbMetadata('00000000', self.path, opener=block)

        class ObservedLock:
            def __init__(self):
                self.lock = threading.Lock()

            def __enter__(self):
                if self.lock.locked():
                    queued.set()  # Signal that the occupied lock is being acquired.
                self.lock.acquire()

            def __exit__(self, *exc):
                self.lock.release()

        client._request_lock = ObservedLock()

        def second():
            outcomes.append(client.enrich(row(title='Second Fixture')))

        first = threading.Thread(target=lambda: outcomes.append(client.enrich(row())))
        another = threading.Thread(target=second)
        first.start()
        self.assertTrue(begun.wait(5))
        another.start()
        self.assertTrue(queued.wait(5))
        client.discard()
        release.set()
        first.join(5)
        another.join(5)
        self.assertFalse(first.is_alive() or another.is_alive())
        self.assertEqual(len(calls), 1)
        self.assertCountEqual(outcomes, [row(), row(title='Second Fixture')])
        self.assertFalse(self.path.exists())

    def test_cached_reads_do_not_wait_for_network(self):
        expected = self.client().enrich(row())
        begun, release, finished = threading.Event(), threading.Event(), threading.Event()

        def block(request, timeout):
            begun.set()
            assert release.wait(5)
            return FakeResponse(reply(Title='Second Fixture'), request.full_url)

        client = OmdbMetadata('00000000', self.path, opener=block)
        first = threading.Thread(target=lambda: client.enrich(row(title='Second Fixture')))
        result = []

        def cached():
            result.append(client.enrich(row()))
            finished.set()

        second = threading.Thread(target=cached)
        first.start()
        self.assertTrue(begun.wait(5))
        second.start()
        try:
            self.assertTrue(finished.wait(2))
            self.assertEqual(result, [expected])
        finally:
            release.set()
            first.join(5)
            second.join(5)

    def test_nfo_late_conflicting_id(self):
        data = (
            b'<movie><uniqueid type="imdb">tt9000001</uniqueid>'
            + b'<uniqueid type="unknown">id</uniqueid>' * 19
            + b'<uniqueid type="imdb">tt9000002</uniqueid></movie>'
        )
        self.assertNotIn('guids', local_metadata(data, 'Movie'))

    def test_bad_cache_timestamp_and_untrusted_fields(self):
        self.client().enrich(row())
        cache = json.loads(self.path.read_text())
        entry = next(iter(cache['entries'].values()))
        entry['at'] = 10**400
        entry['data']['unexpected'] = 'untrusted'
        self.path.write_text(json.dumps(cache))
        result = self.client().enrich(row())
        self.assertEqual(result['scores']['IMDb'], '7.5')
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn('unexpected', self.path.read_text())

    def test_no_paths_and_no_credential_echo(self):
        for title in ('smb://user:pass@server/share/file.mkv', '/mnt/private/movie', 'C:\\private\\movie'):
            original = row(title=title)
            self.assertEqual(self.client().enrich(original), original)
        self.assertFalse(self.requests)
        self.payload = reply(Plot='Reflected API key: 00000000')
        self.assertEqual(self.client().enrich(row()), row())
        self.assertFalse(self.path.exists())

    def test_free_text_credential_reflections_are_not_returned_or_cached(self):
        for plot in ('Invalid key 00000000', 'Your API key is 00000000', '{"apikey": "00000000"}', '00000000'):
            self.payload = reply(Plot=plot)
            self.assertEqual(self.client().enrich(row()), row())
            self.assertFalse(self.path.exists())
        self.payload = reply(Genre='00000000')
        self.assertEqual(self.client().enrich(row()), row())
        self.assertFalse(self.path.exists())
        # A manually restored cache containing an old reflection must be scrubbed.
        self.payload = reply()
        self.client().enrich(row())
        cache = json.loads(self.path.read_text())
        next(iter(cache['entries'].values()))['data']['Plot'] = 'Your key is 00000000'
        self.path.write_text(json.dumps(cache))
        self.payload = reply(Plot='Reflected 00000000')
        self.assertEqual(self.client().enrich(row()), row())
        self.assertNotIn('00000000', self.path.read_text())

    def test_cancel_before_network_does_not_log_provider_failure(self):
        client = self.client()
        original_fetch = client._fetch

        def cancelled(query):
            client.discard()
            return original_fetch(query)

        with patch.object(client, '_fetch', side_effect=cancelled), patch('app.smb_metadata.beta_log.emit') as emit:
            self.assertEqual(client.enrich(row()), row())
        self.assertFalse(self.requests)
        emit.assert_not_called()

    def test_incidental_key_in_year_is_not_credential_echo(self):
        result = self.client('2001').enrich(row())
        self.assertEqual(result['scores']['IMDb'], '7.5')
        self.assertEqual(self.client('2001').enrich(row()), result)
        self.assertEqual(len(self.requests), 1)

    def test_invalid_cached_identity_is_refetched(self):
        self.client().enrich(row())
        cache = json.loads(self.path.read_text())
        entry = next(iter(cache['entries'].values()))
        entry['data']['Type'] = 'series'
        self.path.write_text(json.dumps(cache))
        result = self.client().enrich(row())
        self.assertEqual(result['scores']['IMDb'], '7.5')
        self.assertEqual(len(self.requests), 2)

    def test_request_budget(self):
        c = self.client()
        for i in range(SCAN_REQUESTS + 2):
            self.payload = reply(Title=f'Fixture {i}')
            c.enrich(row(title=f'Fixture {i}'))
        self.assertEqual(len(self.requests), SCAN_REQUESTS)


if __name__ == '__main__':
    unittest.main()
