"""Browse only the user's configured Plex Media Server, not Plex Discover."""

import json, re, time, uuid, urllib.parse as ur
from .core import aggregate_count, Client, quoteid, rows, TICKS, base_url
from .version import APP_NAME, APP_VERSION


def plex_complete(item):
    total = aggregate_count(item.get('leafCount'))
    return bool(total) and aggregate_count(item.get('viewedLeafCount')) == total


def plex_ratings(item):
    ratings = {}

    def score(source, kind, value):
        if not isinstance(source, str) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
            return
        source = source.casefold()
        if 'imdb' in source:
            ratings['IMDb'] = f'{value:g}'
        elif 'rottentomatoes' in source and kind in ('critic', 'audience'):
            ratings['RT publiek' if kind == 'audience' else 'RT critici'] = f'{round(value * 10)}%'
        elif 'themoviedb' in source or 'tmdb' in source:
            ratings['TMDb'] = f'{round(value * 10)}%'

    score(item.get('ratingImage'), 'critic', item.get('rating'))
    score(item.get('audienceRatingImage'), 'audience', item.get('audienceRating'))
    for r in item.get('Rating') or []:
        if isinstance(r, dict):
            score(r.get('image'), r.get('type'), r.get('value'))
    return ratings


class Plex(Client):
    art_provider = 'plex'

    def request(self, path, params=None, data=None, method=None, headers=None, timeout=18):
        h = {
            'X-Plex-Token': self.token,
            'X-Plex-Client-Identifier': self.device,
            'X-Plex-Product': APP_NAME,
            'X-Plex-Version': APP_VERSION,
            'Accept': 'application/json',
            'Authorization': '',
        }
        h.update(headers or {})
        return super().request(path, params, data, method, h, timeout)

    def browse(self, path, params=None, *, timeout=18):
        data = self.json(path, params, timeout=timeout).get('MediaContainer', {})
        return data

    def listpath(self, path, params=None):
        out = []
        offset = 0
        while True:
            d = self.browse(
                path, dict(params or {}, **{'X-Plex-Container-Start': offset, 'X-Plex-Container-Size': 180})
            )
            items = d.get('Metadata', []) or []
            out += items
            offset += len(items)
            if not items or offset >= int(d.get('totalSize', offset)):
                return out

    def libraries(self, *, timeout=18):
        return [
            s
            for s in self.browse('/library/sections', timeout=timeout).get('Directory', [])
            if s.get('type') in ('movie', 'show')
        ]

    def all(self, previous=()):
        items = []
        for s in self.libraries():
            items += self.listpath('/library/sections/' + quoteid(s['key']) + '/all', {'includeGuids': '1'})
        result = self.convert(items)
        # Reuse known results per library snapshot; details are fetched in bulk,
        # not in response to drawing or scrolling each individual poster.
        old = {r['id']: r for r in previous if r.get('type') in ('Movie', 'Series')}
        pending = {}
        now = time.time()
        for row in result:
            if row['type'] not in ('Movie', 'Series'):
                continue
            key = row['id'][2:]
            if not key.isdecimal():
                continue
            cached = old.get(row['id'], {})
            stamp = row.get('ratingStamp', 0)
            if stamp == cached.get('ratingStamp') and 0 <= now - cached.get('ratingChecked', 0) < 604800:
                row['scores'] = {**row['scores'], **cached.get('scores', {})}
                row['ratingChecked'] = cached['ratingChecked']
            else:
                pending[key] = row
        keys = list(pending)
        deadline = time.monotonic() + 9
        for offset in range(0, len(keys), 64):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            batch = keys[offset : offset + 64]
            try:
                payload = self.browse(
                    '/library/metadata/' + ','.join(batch),
                    {'includeMedia': 0, 'includeGuids': 0},
                    timeout=min(3, remaining),
                )
            except Exception:
                # The ordinary collection and its critic scores still work.
                break
            allowed = set(batch)
            for item in payload.get('Metadata') or []:
                key = str(item.get('ratingKey', ''))
                if key not in allowed:
                    continue
                pending[key]['scores'].update(plex_ratings(item))
                pending[key]['ratingChecked'] = now
        return result

    def resume_all(self):
        return self.convert(self.listpath('/library/onDeck', {'includeGuids': '1'}))

    def children(self, id, *, timeout=18, limit=None):
        path = '/library/metadata/' + quoteid(id) + '/children'
        if limit is None:
            return self.convert(self.listpath(path, {'includeGuids': '1'}))
        return self.convert(
            (
                self.browse(
                    path,
                    {'includeGuids': '1', 'X-Plex-Container-Start': 0, 'X-Plex-Container-Size': limit},
                    timeout=timeout,
                ).get('Metadata')
                or []
            )[:limit]
        )

    def detail_native(self, id, *, timeout=18):
        d = self.browse('/library/metadata/' + quoteid(id), {'includeGuids': '1'}, timeout=timeout)
        return (d.get('Metadata') or [{}])[0]

    def set_watched(self, id, watched):
        key = quoteid(id)
        if not key.isdecimal():
            raise ValueError('Invalid Plex ratingKey')
        # A watch action is an explicit user choice on this media item, not a playback event.
        endpoint = '/:/scrobble' if watched else '/:/unscrobble'
        with self.request(
            endpoint, {'identifier': 'com.plexapp.plugins.library', 'key': key}, method='PUT', timeout=6
        ) as result:
            if result.status not in (200, 204):
                raise OSError('Plex did not accept the watch status')
        item = self.detail_native(key, timeout=6)
        if str(item.get('ratingKey')) != key:
            raise OSError('Plex did not confirm the requested watch status')
        converted = self.convert([item])
        if not converted:
            raise OSError('Plex did not return the selected item')
        if converted[0]['played'] != watched:
            raise OSError('Plex did not confirm the requested watch status')
        return {k: converted[0][k] for k in ('played', 'progress', 'ticks')}

    def convert(self, items):
        res = []
        for i in items:
            if not i.get('ratingKey'):
                continue
            t = {'movie': 'Movie', 'show': 'Series', 'season': 'Season', 'episode': 'Episode'}.get(i.get('type'))
            if not t:
                continue
            rated = plex_ratings(i)
            gid = []
            for g in i.get('Guid', []):
                ref = g.get('id', '')
                if '://' in ref:
                    gid.append(ref.casefold())
            fake = {
                'Id': i['ratingKey'],
                'Name': i.get('title'),
                'Type': t,
                'ProductionYear': i.get('year'),
                'Overview': i.get('summary'),
                'RunTimeTicks': int(i.get('duration', 0)) * 10000,
                'UserData': {
                    'Played': plex_complete(i) if t in ('Series', 'Season') else bool(i.get('viewCount')),
                    'PlaybackPositionTicks': int(i.get('viewOffset', 0)) * 10000,
                },
                'SeriesName': i.get('grandparentTitle'),
                'ParentIndexNumber': i.get('parentIndex'),
                'IndexNumber': i.get('index'),
            }
            row = rows([fake])[0]
            row.update(
                id='p_' + row['id'],
                src='plex',
                guids=gid,
                genres=[v['tag'] for v in i.get('Genre', []) if v.get('tag')],
                added=int(i.get('addedAt', 0)),
                year=i.get('year') or 0,
                rating=float(i.get('rating') or i.get('audienceRating') or 0),
                scores=rated,
                ratingStamp=i.get('updatedAt') or 0,
                posterPath=safe(i.get('thumb') or i.get('parentThumb') or i.get('grandparentThumb')),
                backdropPath=safe(i.get('art') or i.get('grandparentArt')),
                season=(i.get('index') if t == 'Season' else i.get('parentIndex')) or 0,
                episode=(i.get('index') or 0) if t == 'Episode' else 0,
            )
            if t == 'Episode':
                series_thumb = safe(i.get('grandparentThumb'))
                series_id = str(i.get('grandparentRatingKey') or '')
                if re.fullmatch(r'/library/metadata/[0-9]+/thumb(?:/[A-Za-z0-9_.-]+)?', series_thumb):
                    row['seriesPosterPath'] = series_thumb
                elif re.fullmatch(r'[0-9]{1,24}', series_id):
                    row['seriesPosterPath'] = '/library/metadata/' + series_id + '/thumb'
            res.append(row)
        return res


def safe(path):
    if (
        not isinstance(path, str)
        or not re.fullmatch(r'/library/(?:metadata|parts)/[A-Za-z0-9_./-]+', path)
        or '..' in path.split('/')
    ):
        return ''
    return path
