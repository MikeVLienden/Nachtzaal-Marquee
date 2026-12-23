"""Preserve library and Home ordering while bounding Home's selection work."""

import random
import unittest

from app.catalog import filtered, latest_titles, merge, ranking_rating, rating_score, top_audience


class CatalogueOptimization(unittest.TestCase):
    def setUp(self):
        randomizer = random.Random(761)
        self.rows = [
            dict(
                id=f'p_{index:03}',
                title=randomizer.choice(['Alpha', 'BETA', 'Stra\u00dfe', 'alpha', 'Zulu']),
                type=randomizer.choice(['Movie', 'Series']),
                added=randomizer.choice([None, 0, -5, 1, 200, 200]),
                year=randomizer.choice([None, 0, 1990, 2010, 2025]),
                src='plex',
                scores=randomizer.choice(
                    [{}, {'RT publiek': '45%'}, {'Critici': '90%'}, {'RT publiek': '0%', 'Critici': '100%'}]
                ),
                genres=randomizer.choice([[], ['Drama'], ['Science Fiction'], ['DramA', 'Action']]),
                played=bool(index % 2),
                sub='2026 min',
            )
            for index in range(250)
        ]
        # Duplicate ordering keys also exercise stable input ordering.
        self.rows += [dict(self.rows[1], sub='duplicate')]

    def test_latest_shelves_match_library_date_order(self):
        for section, typ in [('films', 'Movie'), ('series', 'Series')]:
            for limit in [0, 1, 24, 250]:
                self.assertEqual(latest_titles(self.rows, typ, limit), filtered(self.rows, section, sort=1)[:limit])

    def test_top_shelves_match_reference(self):
        ranked = [(rating_score(row), row) for row in self.rows]
        ranked = [(score, row) for score, row in ranked if score is not None]
        ranked.sort(key=lambda pair: (-pair[0], pair[1]['title'].casefold(), pair[1]['id']))
        for limit in [None, -1, 0, 1, 18, 250]:
            self.assertEqual(top_audience(self.rows, limit), [row for _, row in ranked[:limit]])
        for row in self.rows:
            self.assertEqual(rating_score(row), ranking_rating(row).get('score'))

    def test_filter_casefold_and_seen(self):
        expected = sorted(
            [
                row
                for row in self.rows
                if row['type'] == 'Movie'
                and row['title'] == 'Stra\u00dfe'
                and row['played']
                and any(genre.lower() == 'drama' for genre in row['genres'])
            ],
            key=lambda row: (row['title'].casefold(), row['id']),
        )
        self.assertEqual(filtered(self.rows, 'films', 'STRASSE', seen=2, genre='DRAMA'), expected)

    def test_merge_singletons_do_not_alias_mutable_fields(self):
        row = dict(self.rows[0], guids=[], scores={'RT publiek': '80%'})
        (item,) = merge([row])
        self.assertEqual(item['copies'], [row['id']])
        item['scores']['RT publiek'] = '0%'
        item['copies'].append('other')
        self.assertEqual(row['scores'], {'RT publiek': '80%'})
        self.assertNotIn('copies', row)
        self.assertEqual(
            merge([dict(row, guids=['test://1']), dict(row, guids=['test://1'])])[0]['copies'], [row['id']]
        )


if __name__ == '__main__':
    unittest.main()
