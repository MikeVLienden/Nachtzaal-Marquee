import datetime, hashlib, time, threading, concurrent.futures, urllib.parse as ur
from pathlib import Path
from .core import rows, save_session, load_session, quoteid


def stamp(s):
    try:
        return int(datetime.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp())
    except (ValueError, TypeError, AttributeError):
        return 0


def jf_rows(items):
    result = []
    for i in items:
        rr = rows([i])
        if not rr:
            continue
        row = rr[0]
        gid = [
            k.lower() + '://' + str(v).lower()
            for k, v in (i.get('ProviderIds') or {}).items()
            if v and k.lower() in ('imdb', 'tmdb', 'tvdb')
        ]
        # Jellyfin CommunityRating doesn't certify its upstream source. Never mislabel it IMDb.
        scores = {}
        if i.get('CriticRating') is not None:
            scores['Critici'] = str(round(i['CriticRating'])) + '%'
        if i.get('CommunityRating') is not None:
            scores['Community'] = f'{float(i["CommunityRating"]):.1f}'
        row.update(
            id='j_' + row['id'],
            src='jellyfin',
            guids=gid,
            genres=i.get('Genres') or [],
            added=stamp(i.get('DateCreated')),
            year=i.get('ProductionYear') or 0,
            rating=i.get('CommunityRating') or 0,
            scores=scores,
            season=(i.get('IndexNumber') if row['type'] == 'Season' else i.get('ParentIndexNumber')) or 0,
            episode=(i.get('IndexNumber') or 0) if row['type'] == 'Episode' else 0,
        )
        row['available'] = i.get('LocationType') != 'Virtual' and not i.get('IsMissing', False)
        result.append(row)
    return result


def merge(items, prefer='jellyfin'):
    # Group by connected components: one row can bridge several earlier matches.
    ordered = sorted(items, key=lambda row: row.get('src') != prefer)
    parents = list(range(len(ordered)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    keys = {}
    for index, row in enumerate(ordered):
        for guid in row.get('guids', []):
            # Experimental file sources have no server-verified media identity.
            # Do not let a scraper/NFO cause playback of a different edition.
            key = (row['type'], guid, row['id'] if row.get('src') in ('smb', 'nfs') else '')
            first = keys.setdefault(key, index)
            left, right = sorted((root(index), root(first)))
            parents[right] = left

    groups = {}
    for index, row in enumerate(ordered):
        groups.setdefault(root(index), []).append(row)

    merged = []
    for group in groups.values():
        # Stabilize the lead and score precedence within each group, not catalogue order.
        group.sort(key=lambda row: (row.get('src') != prefer, row['id']))
        item = dict(group[0], copies=[], scores={})
        for row in group:
            if row['id'] not in item['copies']:
                item['copies'].append(row['id'])
            for label, score in (row.get('scores') or {}).items():
                item['scores'].setdefault(label, score)
        merged.append(item)
    return merged


def _percent(raw):
    if (
        not isinstance(raw, str)
        or not 2 <= len(raw) <= 4
        or not raw.endswith('%')
        or not raw[:-1].isascii()
        or not raw[:-1].isdigit()
    ):
        return None
    score = int(raw[:-1])
    return score if 0 <= score <= 100 else None


def rt_audience(row):
    # Plex normalizes provider-certified Rotten Tomatoes audience ratings to 'NN%'.
    return _percent((row.get('scores') or {}).get('RT publiek'))


def ranking_rating(row):
    """Return the exact score and source used for ranking a merged catalogue row."""
    score = rt_audience(row)
    if score is not None:
        return {'score': score, 'source': 'rt-audience'}
    score = _percent((row.get('scores') or {}).get('Critici'))
    return {'score': score, 'source': 'jellyfin-critic'} if score is not None else {}


def rating_score(row):
    return ranking_rating(row).get('score')


def top_audience(items, limit=18):
    """Home uses the same score as sorting Films and Series by rating."""
    ranked = [(rating_score(row), row) for row in items]
    ranked = [(score, row) for score, row in ranked if score is not None]
    ranked.sort(key=lambda pair: (-pair[0], pair[1]['title'].casefold(), pair[1]['id']))
    return [row for _, row in ranked[:limit]]


def filtered(items, key, query='', sort=0, seen=0, genre='', *, descending=None):
    r = [
        i
        for i in items
        if (key not in ('films', 'series') or i['type'] == ('Movie' if key == 'films' else 'Series'))
        and (not query or query.casefold() in (i['title'] + ' ' + i.get('sub', '')).casefold())
        and (not seen or i.get('played', False) == (seen == 2))
        and (not genre or genre.casefold() in {g.casefold() for g in i.get('genres', [])})
    ]
    r.sort(key=lambda i: (i['title'].casefold(), i['id']), reverse=sort == 0 and bool(descending))
    if sort not in (1, 2, 3):
        return r
    reverse = True if descending is None else descending
    if key not in ('films', 'series'):
        r.sort(key=lambda i: i.get(['', 'added', 'year', 'rating'][sort]) or 0, reverse=reverse)
        return r

    def value(row):
        return rating_score(row) if sort == 3 else (row.get('added' if sort == 1 else 'year') or None)

    ranked = []
    missing = []
    for row in r:
        score = value(row)
        if score is None:
            missing.append(row)
        else:
            ranked.append((score, row))
    ranked.sort(key=lambda pair: pair[0], reverse=reverse)
    return [row for _, row in ranked] + missing


def purge_caches(folder, keep):
    """Remove library caches of earlier sign-ins; keep those of active catalogues."""
    keep = {Path(path).name for path in keep}
    failed = None
    for path in Path(folder).glob('catalog-*.json'):
        if path.name in keep:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            failed = error
    if failed:
        raise failed


class Catalog:
    def __init__(self, id, client, folder):
        self.live_art = frozenset()
        self.kind = id
        self.c = client
        self.lock = threading.Lock()
        self.refresh_lock = threading.Lock()
        self.discarded = False
        digest = hashlib.sha256((client.base + '\0' + client.uid + '\0' + client.token).encode()).hexdigest()[:20]
        self.path = folder / ('catalog-' + digest + '.json')
        try:
            self.snap = load_session(self.path)
        except (ValueError, OSError):
            self.snap = {}

    def discard(self, *, remove_cache=True):
        # Serialize cache removal with publishing, not with the network fetch.
        with self.lock:
            self.discarded = True
            self.snap = {}
            self.live_art = frozenset()
            if remove_cache:
                self.path.unlink(missing_ok=True)

    def refresh(self, *, wait_for_initial=False):
        if not self.refresh_lock.acquire(blocking=wait_for_initial):
            return
        try:
            # Joining an in-flight initial home refresh must not publish a spurious empty catalogue.
            if self.discarded or (wait_for_initial and self.snap):
                return
            if self.kind == 'plex':
                lib = self.c.all(self.snap.get('library', []))
                resume = self.c.resume_all()
            else:
                raw = []
                start = 0
                while True:
                    r = self.c.items(Recursive='true', IncludeItemTypes='Movie,Series', StartIndex=start, Limit=160)
                    items = r.get('Items', [])
                    raw += items
                    start += len(items)
                    if not items or start >= r.get('TotalRecordCount', start):
                        break
                lib = jf_rows(raw)
                resume = jf_rows(self.c.resume())
            snap = {'library': lib, 'resume': resume, 'at': time.time()}
            # Restored disk metadata is not authority for keeping an authenticated
            # screen alive. Authorize only artwork from a successful live library read.
            art = (
                frozenset(
                    p
                    for row in lib + resume
                    for p in (row.get('posterPath'), row.get('backdropPath'), row.get('seriesPosterPath'))
                    if p
                )
                if self.kind == 'plex'
                else frozenset()
            )
            with self.lock:
                if not self.discarded:
                    save_session(self.path, snap)
                    self.snap = snap
                    self.live_art = art
        except Exception:
            with self.lock:
                self.live_art = frozenset()
            raise
        finally:
            self.refresh_lock.release()

    def children(self, id, *, timeout=18, limit=None):
        if self.kind == 'plex':
            return self.c.children(id, timeout=timeout, limit=limit)
        raw = []
        start = 0
        while True:
            r = self.c.items(
                ParentId=quoteid(id),
                SortBy='ParentIndexNumber,IndexNumber,SortName',
                SortOrder='Ascending',
                StartIndex=start,
                Limit=min(100, limit - start) if limit else 100,
                timeout=timeout,
            )
            val = r.get('Items', [])
            raw += val
            start += len(val)
            if not val or start >= r.get('TotalRecordCount', start) or (limit and start >= limit):
                break
        return jf_rows(raw if limit is None else raw[:limit])
