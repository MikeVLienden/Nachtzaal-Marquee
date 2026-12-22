import threading
import unittest
from types import SimpleNamespace
from app.quality_preview import variants, read_preview, LatestPreview


class JF:
    uid = 'test'

    def __init__(self):
        self.calls = []

    def detail(self, id, *, timeout):
        self.calls.append(id)
        source = {'Id': id, 'Name': 'Test title', 'ProviderIds': {'Imdb': 'tt1234567'}, 'RunTimeTicks': 50_000_000}
        if id == 'show':
            return dict(source, Type='Series')
        if id == 'unknown':
            return dict(source, Type='Movie')
        if id == 'ep':
            return dict(source, Type='Episode', IndexNumber=2, ParentIndexNumber=1, **JF_SOURCE)
        return dict(source, Type='Movie', **JF_SOURCE)

    def json(self, path, p, *, timeout):
        self.calls.append(path)
        if path == '/Shows/show/Episodes':
            assert p['Limit'] == 1
            return {'Items': [self.detail('ep', timeout=timeout)]}
        if path == '/Items':
            return {'Items': []}
        raise AssertionError(path)


JF_SOURCE = {
    'MediaSources': [
        {
            'MediaStreams': [
                {'Type': 'Video', 'Codec': 'hevc', 'Width': 3840, 'Height': 1600, 'VideoRangeType': 'HDR10'},
                {'Type': 'Audio', 'Codec': 'eac3', 'Channels': 6, 'ChannelLayout': '5.1(side)'},
                {'Type': 'Audio', 'Codec': 'aac', 'Channels': 2},
            ]
        }
    ]
}


class Plex:
    def detail_native(self, id, *, timeout):
        return {
            'ratingKey': id,
            'title': 'Test title',
            'type': 'movie',
            'Guid': [{'id': 'imdb://' + ('tt1234999' if id == 'bad' else 'tt1234567')}],
            'duration': 5000,
            'Media': [{'videoResolution': '1080', 'audioCodec': 'aac', 'audioChannels': 2, 'Part': [{}]}],
        }


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.jf = JF()
        self.cats = {
            'plex': SimpleNamespace(kind='plex', c=Plex()),
            'jellyfin': SimpleNamespace(kind='jellyfin', c=self.jf),
        }

    def test_same_source_versions(self):
        self.assertEqual(
            read_preview(self.cats, ('j_film', 'p_film'), 'Movie')['labels'],
            ['4K · HDR10 · Dolby Digital+ 5.1 / AAC stereo', '1080p · AAC stereo'],
        )
        self.assertEqual(self.jf.calls, ['film'])

    def test_nonmatching_and_unknown(self):
        self.assertEqual(len(read_preview(self.cats, ('j_film', 'p_bad'), 'Movie')['labels']), 1)
        self.assertEqual(read_preview(self.cats, ('j_unknown',), 'Movie')['labels'], [])

    def test_scope_by_episode(self):
        r = read_preview(self.cats, ('j_show',), 'Series')
        self.assertEqual(r['scope'], 'Voorbeeld S1 · E2')
        self.assertEqual(len(r['labels']), 1)

    def test_no_invented_dynamic_range_or_surround(self):
        data = {
            'Media': [
                {
                    'width': 1920,
                    'height': 800,
                    'videoCodec': 'hevc',
                    'Part': [
                        {
                            'Stream': [
                                {'streamType': 1, 'colorTrc': 'smpte2084', 'bitDepth': 10},
                                {'streamType': 2, 'codec': 'eac3', 'channels': 6},
                            ]
                        }
                    ],
                }
            ]
        }
        self.assertEqual(variants('plex', data), ['1080p · HDR (PQ) · Dolby Digital+ 6 kan.'])

    def test_focus_backlog(self):
        worker = LatestPreview()
        entered = threading.Event()
        unblock = threading.Event()
        done = threading.Event()
        calls = []
        outputs = []

        def slow(current):
            entered.set()
            unblock.wait(2)
            self.assertFalse(current())
            return {'labels': ['old']}

        def quick(k):
            def get(current):
                calls.append(k)
                return {'labels': [k]}

            return get

        def emit(k, v):
            outputs.append(k)
            done.set()

        worker.request('a', slow, emit)
        self.assertTrue(entered.wait(2))
        worker.request('b', quick('b'), emit)
        worker.request('c', quick('c'), emit)
        unblock.set()
        self.assertTrue(done.wait(2))
        self.assertEqual(calls, ['c'])
        self.assertEqual(outputs, ['c'])
        done.clear()
        worker.request('c', quick('c'), emit)
        self.assertTrue(done.wait(2))
        self.assertEqual(calls, ['c'])
