import tempfile
import threading
import unittest
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace

from app.catalog import Catalog, filtered, merge, purge_caches, ranking_rating
from app.core import save_session
from app.i18n import message
from app.main import Backend
from app.plex import safe


class ReviewRegressions(unittest.TestCase):
    def test_home_and_library_use_audience_then_jellyfin_critic_scores(self):
        def row(id_, scores, rating, **extra):
            return {
                'id': id_,
                'title': id_,
                'type': 'Movie',
                'src': 'plex',
                'scores': scores,
                'rating': rating,
                **extra,
            }

        community = row('community', {'Community': '9.9'}, 9.9)
        critic = row('critic', {'RT critici': '100%'}, 10)
        zero = row('zero', {'RT publiek': '0%'}, 9)
        audience = row('audience', {'RT publiek': '80%', 'RT critici': '10%'}, 1, guids=['imdb://tt1'])
        duplicate = row('j-audience', {'Community': '9.5'}, 9.5, guids=['imdb://tt1'])
        duplicate['src'] = 'jellyfin'
        jellyfin_critic = row('j-critic', {'Critici': '90%', 'Community': '6.1'}, 6.1, src='jellyfin')
        # A Plex audience score wins over the Jellyfin critic score of the same title.
        both = row('both', {'RT publiek': '50%'}, 5, guids=['imdb://tt2'])
        both_j = row('j-both', {'Critici': '99%'}, 9, guids=['imdb://tt2'], src='jellyfin')
        library = merge([community, critic, zero, audience, duplicate, jellyfin_critic, both, both_j], 'jellyfin')
        backend = SimpleNamespace(
            all_=lambda field: library if field == 'library' else [],
            decorate=lambda items, **kwargs: items,
        )
        top = next(s for s in Backend.homes(backend) if s['key'] == 'top')
        self.assertEqual([r['id'] for r in top['items']], ['j-critic', 'j-audience', 'j-both', 'zero'])
        for key in ('films', 'series'):
            media_type = 'Movie' if key == 'films' else 'Series'
            for descending, expected in (
                (True, ['j-critic', 'j-audience', 'j-both', 'zero']),
                (False, ['zero', 'j-both', 'j-audience', 'j-critic']),
            ):
                ranked = filtered([dict(r, type=media_type) for r in library], key, sort=3, descending=descending)
                self.assertEqual([r['id'] for r in ranked], expected + ['community', 'critic'])

    def test_bridge_merges_all_matching_groups_without_changing_preferred_row(self):
        def row(id_, source, guids, scores, media_type='Movie'):
            return dict(
                id=id_, src=source, type=media_type, guids=guids, scores=scores, title=id_, played=id_ == 'j_preferred'
            )

        imdb, tmdb = 'imdb://tt1', 'tmdb://1'
        preferred = row('j_preferred', 'jellyfin', [tmdb], {'Critici': '90%'})
        plex = row('p_plex', 'plex', [imdb], {'IMDb': '7.0', 'RT publiek': '82%'})
        bridge = row('p_z_bridge', 'plex', [imdb, tmdb], {'IMDb': '6.0'})
        series = row('p_series', 'plex', [imdb, tmdb], {}, 'Series')
        for guid_order in ([imdb, tmdb], [tmdb, imdb]):
            linked = dict(bridge, guids=guid_order)
            movie, other = merge([plex, preferred, linked, series], 'jellyfin')
            self.assertEqual(movie['id'], preferred['id'])
            self.assertTrue(movie['played'])
            self.assertEqual(movie['copies'], ['j_preferred', 'p_plex', 'p_z_bridge'])
            self.assertEqual(movie['scores'], {'Critici': '90%', 'IMDb': '7.0', 'RT publiek': '82%'})
            self.assertEqual(other['copies'], ['p_series'])
            self.assertEqual(merge([plex, preferred, linked], 'plex')[0]['id'], 'p_plex')
        self.assertNotIn('copies', preferred)
        self.assertEqual(preferred['scores'], {'Critici': '90%'})

    def test_bridge_lead_is_stable_across_api_order(self):
        imdb, tmdb = 'imdb://tt1', 'tmdb://1'

        def row(id_, source, guids, score):
            return dict(id=id_, src=source, type='Movie', title=id_, guids=guids, scores={'IMDb': score})

        a = row('p_a', 'plex', [imdb], '8')
        b = row('p_b', 'plex', [tmdb], '7')
        bridge = row('j_bridge', 'jellyfin', [imdb, tmdb], '6')
        for order in permutations([a, b, bridge]):
            for source, expected, copies in (
                ('plex', a, ['p_a', 'p_b', 'j_bridge']),
                ('jellyfin', bridge, ['j_bridge', 'p_a', 'p_b']),
            ):
                (movie,) = merge(order, source)
                self.assertEqual(movie['id'], expected['id'])
                self.assertEqual(movie['scores'], expected['scores'])
                self.assertEqual(movie['copies'], copies)

    def test_plex_asset_path_allowlist(self):
        for path in ('/library/metadata/101/thumb/2026', '/library/parts/10/a-b_3.mkv'):
            self.assertEqual(safe(path), path)
        self.assertEqual(safe('/library/metadata/101/thumb%'), '')

    def test_discard_cannot_be_undone_by_an_inflight_refresh(self):
        entered, resume = threading.Event(), threading.Event()

        def run_fetch(_):
            entered.set()
            if not resume.wait(5):
                raise TimeoutError('test did not release fetch')
            return [{'posterPath': '/library/metadata/1/thumb'}]

        with tempfile.TemporaryDirectory() as tmp:
            provider = SimpleNamespace(
                base='http://localhost:32400', uid='uid', token='current', all=run_fetch, resume_all=lambda: []
            )
            catalogue = Catalog('plex', provider, Path(tmp))
            other = Catalog('plex', SimpleNamespace(base=provider.base, uid='other', token='other'), Path(tmp))
            for cat in (catalogue, other):
                save_session(cat.path, {'library': []})
            errors = []

            def refresh():
                try:
                    catalogue.refresh()
                except Exception as error:
                    errors.append(error)

            worker = threading.Thread(target=refresh)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                catalogue.discard()
            finally:
                resume.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertFalse(errors)
            self.assertFalse(catalogue.path.exists())
            self.assertEqual(catalogue.snap, {})
            self.assertFalse(catalogue.live_art)
            self.assertTrue(other.path.exists())

    def test_ranking_score_preserves_source_and_zero(self):
        for scores, expected in (
            ({'IMDb': '6', 'RT critici': '45%', 'Critici': '95%'}, {'source': 'jellyfin-critic', 'score': 95}),
            ({'RT publiek': '0%', 'Critici': '95%'}, {'source': 'rt-audience', 'score': 0}),
            ({'RT critici': '45%', 'Community': '9.5'}, {}),
        ):
            self.assertEqual(ranking_rating({'scores': scores}), expected)

    def test_relink_retires_old_refresh_and_preserves_cache_only_for_same_account(self):
        for token in ('old', 'new'):
            with self.subTest(token=token), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                entered, resume = threading.Event(), threading.Event()

                def fetch(_):
                    entered.set()
                    if not resume.wait(5):
                        raise TimeoutError('test did not release fetch')
                    return [{'title': 'late library result'}]

                def client(value):
                    return SimpleNamespace(
                        base='http://localhost:32400', uid='uid', token=value, all=fetch, resume_all=lambda: []
                    )

                previous = Catalog('plex', client('old'), folder)
                cached = {'library': [{'title': 'cached'}]}
                save_session(previous.path, cached)
                hub = SimpleNamespace(
                    cfg=folder / 'session.json',
                    catalogs={'plex': previous},
                    relays={},
                    epoch=0,
                    changed=SimpleNamespace(emit=lambda: None),
                )
                worker = threading.Thread(target=previous.refresh)
                worker.start()
                try:
                    self.assertTrue(entered.wait(5))
                    Backend._replaceCatalogue(hub, 'plex', client(token))
                    replacement = hub.catalogs['plex']
                    self.assertEqual(previous.path.exists(), token == 'old')
                    self.assertEqual(replacement.snap, cached if token == 'old' else {})
                    Backend._detachCatalogue(hub, 'plex')
                finally:
                    resume.set()
                    worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertTrue(previous.discarded)
                self.assertFalse(list(folder.glob('catalog-*.json')))

    def test_sign_out_purges_stale_caches_but_keeps_active_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            active = folder / 'catalog-active.json'
            stale = [folder / 'catalog-old1.json', folder / 'catalog-old2.json']
            unrelated = [folder / 'session.json', folder / 'plex.json', folder / 'preferences.json']
            for path in [active, *stale, *unrelated]:
                save_session(path, {'x': 1})
            purge_caches(folder, [active])
            self.assertTrue(active.exists())
            self.assertFalse(any(path.exists() for path in stale))
            self.assertTrue(all(path.exists() for path in unrelated))

    def test_logout_errors_can_be_shown_in_english(self):
        self.assertEqual(
            message('en', 'Afgemeld, maar de lokale bibliotheekcache kon niet worden gewist.'),
            'Signed out, but the local library cache could not be removed.',
        )


if __name__ == '__main__':
    unittest.main()
