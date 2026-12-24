import datetime, hashlib, heapq, time, threading, concurrent.futures, urllib.parse as ur
from pathlib import Path
from .core import rows, save_session, load_session, quoteid
from .diagnostics import log_failure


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
        # Most entries have no matching duplicates. Copy their mutable score
        # and copies containers without sorting or iterating a singleton group.
        if len(group) == 1:
            row = group[0]
            merged.append(dict(row, copies=[row['id']], scores=dict(row.get('scores') or {})))
            continue
        # Stabilize the lead and score precedence within each group, not catalogue order.
        group.sort(key=lambda row: (row.get('src') != prefer, row['id']))
        item = dict(group[0], copies=[], scores={})
        seen_ids = set()
        for row in group:
            if row['id'] not in seen_ids:
                seen_ids.add(row['id'])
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
    score = rt_audience(row)
    return score if score is not None else _percent((row.get('scores') or {}).get('Critici'))


def top_audience(items, limit=18):
    """Home uses the same score as sorting Films and Series by rating."""
    ranked = ((score, row) for row in items if (score := rating_score(row)) is not None)
    if limit is None or limit < 0:
        # Keep slicing semantics for unlimited or negative limits.
        chosen = sorted(ranked, key=lambda pair: (-pair[0], pair[1]['title'].casefold(), pair[1]['id']))[:limit]
    else:
        chosen = heapq.nsmallest(limit, ranked, key=lambda pair: (-pair[0], pair[1]['title'].casefold(), pair[1]['id']))
    return [row for _, row in chosen]


def latest_titles(items, media_type, limit=24):
    """Select a bounded Home shelf with the same ordering as Date Added."""
    return heapq.nsmallest(
        limit,
        (row for row in items if row['type'] == media_type),
        key=lambda row: (not row.get('added'), -(row.get('added') or 0), row['title'].casefold(), row['id']),
    )


def filtered(items, key, query='', sort=0, seen=0, genre='', *, descending=None):
    media_type = 'Movie' if key == 'films' else 'Series' if key == 'series' else None
    query = query.casefold() if query else ''
    genre = genre.casefold() if genre else ''
    played = seen == 2
    r = [
        i
        for i in items
        if (media_type is None or i['type'] == media_type)
        and (not query or query in (i['title'] + ' ' + i.get('sub', '')).casefold())
        and (not seen or i.get('played', False) == played)
        and (not genre or genre in {g.casefold() for g in i.get('genres', [])})
    ]
    r.sort(key=lambda i: (i['title'].casefold(), i['id']), reverse=sort == 0 and bool(descending))
    if sort not in (1, 2, 3):
        return r
    reverse = True if descending is None else descending
    if media_type is None:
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
        self.refresh_watch_updates = None
        self.watch_revision = self.resume_revision = self.full_refresh_revision = 0
        self.pending_watch_updates = {}
        self.discarded = False
        digest = hashlib.sha256((client.base + '\0' + client.uid + '\0' + client.token).encode()).hexdigest()[:20]
        self.path = folder / ('catalog-' + digest + '.json')
        try:
            self.snap = load_session(self.path)
            legacy = self.snap.get('aggregatePlayed') is not True
            for field in ('library', 'resume'):
                rows = self.snap.get(field, [])
                if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                    raise ValueError('Malformed catalogue snapshot')
                # Older snapshots could mark a whole show from one viewed episode.
                if legacy:
                    for row in rows:
                        if row.get('type') in ('Series', 'Season'):
                            row['played'] = False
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

    @staticmethod
    def _watch_snapshot(snap, id, data, fields=('library', 'resume')):
        result = dict(snap)
        for key in fields:
            if key in result:
                result[key] = [
                    dict(row, **data) if row.get('id') == id else row
                    for row in result[key]
                    if not (key == 'resume' and row.get('id') == id and not data.get('progress'))
                ]
        return result

    def apply_watch_status(self, id, data):
        # Keep the confirmed status even if a refresh is reading an older
        # server snapshot. Preserve other newly fetched rows and never turn
        # an uninitialized catalogue into a misleading empty snapshot.
        with self.lock:
            if self.discarded:
                return
            self.watch_revision += 1
            if id in self.pending_watch_updates:
                old_ticks = self.pending_watch_updates[id][2]
            else:
                old_ticks = {
                    field: next((row.get('ticks') for row in self.snap.get(field, []) if row.get('id') == id), None)
                    for field in ('library', 'resume')
                }
            self.pending_watch_updates[id] = (self.watch_revision, dict(data), old_ticks)
            if self.refresh_watch_updates is not None:
                self.refresh_watch_updates[id] = dict(data)
            if self.snap:
                self.snap = self._watch_snapshot(self.snap, id, data)
                try:
                    save_session(self.path, self.snap)
                except (OSError, ValueError, TypeError) as error:
                    log_failure('watch-cache', error, provider=self.kind)

    @staticmethod
    def _art_paths(rows):
        return frozenset(
            p
            for row in rows
            for p in (row.get('posterPath'), row.get('backdropPath'), row.get('seriesPosterPath'))
            if p
        )

    def _begin_watch_refresh(self):
        self.refresh_watch_updates = {}
        return self.watch_revision

    def _finish_watch_refresh(self, revision):
        self.resume_revision = revision
        # Later mutations still require a newer server request.
        self.pending_watch_updates = {
            id: (version, data, old_ticks)
            for id, (version, data, old_ticks) in self.pending_watch_updates.items()
            if version > revision
        }

    def _reconcile_watch(self, snap, pending):
        # Treat the first response after a confirmed explicit action as
        # stale when its offset is unchanged or there is no reliable prior
        # offset. A different nonzero offset is evidence of other playback.
        # Evaluate each collection independently: a stale On Deck row must
        # never overwrite genuinely newer progress in the library. Later
        # refreshes have no pending override and trust the server again.
        for id, (_, data, old_ticks) in pending.items():
            for field in ('library', 'resume'):
                row = next((r for r in snap.get(field, []) if r.get('id') == id), None)
                if row is not None and (
                    old_ticks.get(field) is None or not row.get('progress') or row.get('ticks') == old_ticks.get(field)
                ):
                    snap = self._watch_snapshot(snap, id, data, (field,))
        for id, data in self.refresh_watch_updates.items():
            snap = self._watch_snapshot(snap, id, data)
        return snap

    def refresh_watch_resume(self):
        # Only Plex On Deck can change as a result of a Plex watch action.
        # Wait behind any full refresh, coalesce queued updates, and preserve
        # confirmed changes made while this narrower request is in flight.
        with self.refresh_lock:
            with self.lock:
                if self.discarded or not self.snap or self.resume_revision == self.watch_revision:
                    return False
                revision = self._begin_watch_refresh()
                pending = dict(self.pending_watch_updates)
            try:
                resume = self.c.resume_all()
                with self.lock:
                    if self.discarded:
                        return False
                    snap = dict(self.snap, resume=resume)
                    snap = self._reconcile_watch(snap, pending)
                    self.snap = snap
                    # A resume-only read may authorize fresh resume art, but
                    # cannot authorize artwork from a disk-cached library.
                    self.live_art = (self.live_art & self._art_paths(snap.get('library', []))) | self._art_paths(
                        snap['resume']
                    )
                    self._finish_watch_refresh(revision)
                    try:
                        save_session(self.path, snap)
                    except (OSError, ValueError, TypeError) as error:
                        log_failure('watch-cache', error, provider=self.kind)
                return True
            finally:
                with self.lock:
                    self.refresh_watch_updates = None

    def refresh(self, *, wait_for_initial=False):
        with self.lock:
            full_revision = self.full_refresh_revision
        if not self.refresh_lock.acquire(blocking=wait_for_initial):
            if self.kind != 'plex':
                return
            # A resume-only refresh cannot satisfy a user's full Home
            # refresh. Wait in the background, coalescing any completed
            # full refresh; bound the wait if the server is unresponsive.
            if not self.refresh_lock.acquire(timeout=25):
                log_failure('catalogue-refresh', TimeoutError(), provider=self.kind)
                return False
        try:
            # Joining an in-flight initial home refresh must not publish a spurious empty catalogue.
            with self.lock:
                if self.discarded or (wait_for_initial and self.snap) or self.full_refresh_revision != full_revision:
                    return
                revision = self._begin_watch_refresh()
                pending = dict(self.pending_watch_updates)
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
            snap = {'library': lib, 'resume': resume, 'at': time.time(), 'aggregatePlayed': True}
            with self.lock:
                if not self.discarded:
                    snap = self._reconcile_watch(snap, pending)
                    # Only artwork from a successful live library read may
                    # keep an authenticated screen alive.
                    art = self._art_paths(snap['library'] + snap['resume']) if self.kind == 'plex' else frozenset()
                    save_session(self.path, snap)
                    self.snap = snap
                    self.live_art = art
                    self._finish_watch_refresh(revision)
                    self.full_refresh_revision += 1
        except Exception:
            with self.lock:
                self.live_art = frozenset()
            raise
        finally:
            with self.lock:
                self.refresh_watch_updates = None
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
