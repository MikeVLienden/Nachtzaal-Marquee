"""Kodi-style sidecar metadata and optional, explicit OMDb enrichment for SMB.

No SMB paths, credentials, or personal account information leave the device.
Only the IMDb identifier or a title/year is sent when an OMDb key is supplied.
"""

import hashlib
import http.client
import json
import math
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from . import beta_log
from .core import RejectRedirect, load_session, save_session
from .diagnostics import failure_category

OMDB_ENDPOINT = 'https://www.omdbapi.com/'
MAX_NFO = 256 * 1024
MAX_REPLY = 256 * 1024
MAX_CACHE = 8 * 1024 * 1024
CACHE_ROWS = 1500
CACHE_TTL = 7 * 86400
MISS_TTL = 86400
REQUEST_TIMEOUT = 4
SCAN_BUDGET = 16
SCAN_REQUESTS = 8
_CANCELLED = object()

_KIND = {'Movie': ('movie', 'movie'), 'Series': ('tvshow', 'series'), 'Episode': ('episodedetails', 'episode')}
_ID = {'imdb': r'tt[0-9]{7,12}', 'tmdb': r'[1-9][0-9]{0,11}', 'tvdb': r'[1-9][0-9]{0,11}'}
_RATING_LABELS = {
    'imdb': ('IMDb', 10),
    'tmdb': ('TMDb', 10),
    'themoviedb': ('TMDb', 10),
    'tvdb': ('TVDb', 10),
    'thetvdb': ('TVDb', 10),
    'tomatometer': ('RT critici', 100),
    'popcornmeter': ('RT publiek', 100),
    'rottentomatoescritic': ('RT critici', 100),
    'rottentomatoesaudience': ('RT publiek', 100),
    'rottentomatoes': ('Rotten Tomatoes', 100),
}


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    # Do not let provider text inject UI markup or invisible direction controls.
    value = ''.join(c for c in value[:limit] if c in '\n\t' or unicodedata.category(c) not in ('Cc', 'Cf', 'Cs'))
    value = value.strip().replace('<', '\u2039').replace('>', '\u203a')
    if value == 'N/A':
        return ''
    return value


def _year(value):
    value = str(value or '')
    if re.fullmatch(r'[0-9]{4}', value) and 1870 <= int(value) <= 2199:
        return int(value)
    return 0


def _guid(provider, value):
    if provider in _ID and isinstance(value, str) and re.fullmatch(_ID[provider], value):
        return provider + '://' + value
    return ''


def _rating(value, scale, result_scale):
    try:
        rating, scale = float(value), float(scale)
        if not math.isfinite(rating) or not math.isfinite(scale) or scale <= 0 or not 0 <= rating <= scale:
            return ''
    except (ValueError, TypeError, OverflowError):
        return ''
    # Only the 0-10 and 0-100 conventions are unambiguously supported.
    if scale not in (10, 100):
        return ''
    return f'{round(rating * 100 / scale)}%' if result_scale == 100 else f'{rating * 10 / scale:.1f}'


def local_metadata(data, kind):
    """Parse an expected Kodi NFO root; reject DTDs/entities, external URLs and oversized input."""
    if kind not in _KIND or not isinstance(data, bytes) or len(data) > MAX_NFO:
        return {}
    try:
        xml = data.decode('utf-8-sig')
        if '<!doctype' in xml.casefold() or '<!entity' in xml.casefold():
            return {}
        root = ET.fromstring(xml)
    except (UnicodeError, ET.ParseError, ValueError):
        return {}
    if root.tag != _KIND[kind][0]:
        return {}
    result = {}
    for key, tag, limit in (('title', 'title', 400), ('overview', 'plot', 4000)):
        value = _text(root.findtext(tag), limit)
        if value:
            result[key] = value
    year = _year(root.findtext('year')) or _year((root.findtext('premiered') or '')[:4])
    if year:
        result['year'] = year
    genres = list(dict.fromkeys(x for g in root.findall('genre')[:30] if (x := _text(g.text, 80))))
    if genres:
        result['genres'] = genres
    # Scan all supported IDs within the already bounded XML document. A later
    # conflicting ID must invalidate the provider even if it is after numerous
    # unknown IDs.
    values = {}
    for item in root.findall('uniqueid'):
        provider = item.get('type', '').lower()
        guid = _guid(provider, (item.text or '').strip())
        if guid:
            values.setdefault(provider, set()).add(guid)
    guids = [next(iter(items)) for items in values.values() if len(items) == 1]
    if guids:
        result['guids'] = guids
    scores = {}
    for item in root.findall('./ratings/rating')[:30]:
        label = _RATING_LABELS.get(item.get('name', '').lower())
        if label:
            name, scale = label
            score = _rating(item.findtext('value'), item.get('max', '10'), scale)
            if score:
                scores.setdefault(name, score)
    # Generic criticrating is not guaranteed to name Rotten Tomatoes.
    if scores:
        result['scores'] = scores
    return result


def _normalized(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def _query(row):
    if row.get('type') not in ('Movie', 'Series'):
        return {}
    kind = _KIND[row['type']][1]
    imdb = [
        g.split('://')[1]
        for g in row.get('guids', ())
        if isinstance(g, str) and re.fullmatch(r'imdb://tt[0-9]{7,12}', g)
    ]
    if imdb:
        return {'i': imdb[0], 'type': kind} if len(set(imdb)) == 1 else {}
    title = _text(row.get('title'), 400)
    year = _year(row.get('year'))
    # Without a known year or ID, remakes and identical titles are ambiguous.
    if title and year and '/' not in title and '\\' not in title:
        return {'t': title, 'y': str(year), 'type': kind}
    return {}


def _parse_omdb(data, query):
    """Return only exact-ID or exact-title/year/type matches; don't guess ratings."""
    if not isinstance(data, dict) or data.get('Response') != 'True' or data.get('Type') != query['type']:
        return {}
    guid = _guid('imdb', data.get('imdbID'))
    if not guid or ('i' in query and guid.removeprefix('imdb://') != query['i']):
        return {}
    title = _text(data.get('Title'), 400)
    year = _year(_text(data.get('Year'), 20)[:4])
    if 't' in query and (_normalized(title) != _normalized(query['t']) or str(year) != query['y']):
        return {}
    result = {'guids': [guid]}
    if title:
        result['title'] = title
    if year:
        result['year'] = year
    overview = _text(data.get('Plot'), 4000)
    if overview:
        result['overview'] = overview
    genres = [x for g in _text(data.get('Genre'), 1000).split(',')[:30] if (x := _text(g, 80))]
    if genres:
        result['genres'] = genres
    scores = {}
    imdb_score = _rating(data.get('imdbRating'), 10, 10)
    if imdb_score:
        scores['IMDb'] = imdb_score
    # OMDb's generic Source: Rotten Tomatoes is not explicitly an audience or critic
    # score in the API contract. Keep its provenance visible, never use it for ranking.
    ratings = data.get('Ratings')
    if isinstance(ratings, list):
        for item in ratings[:30]:
            if not isinstance(item, dict):
                continue
            raw = item.get('Value')
            if not isinstance(raw, str):
                continue
            if item.get('Source') == 'Rotten Tomatoes' and re.fullmatch(r'[0-9]{1,3}%', raw):
                score = _rating(raw[:-1], 100, 100)
                if score:
                    scores.setdefault('Rotten Tomatoes (OMDb)', score)
            if item.get('Source') == 'Internet Movie Database' and re.fullmatch(r'[0-9]{1,2}(?:\.[0-9]+)?/10', raw):
                score = _rating(raw[:-3], 10, 10)
                if score:
                    scores.setdefault('IMDb', score)
    if scores:
        result['scores'] = scores
    return result


def _merge(row, data):
    if not data:
        return row.copy()
    result = dict(row)
    for key in ('title', 'overview', 'year', 'genres'):
        if not row.get(key) and data.get(key):
            result[key] = data[key]
    result['guids'] = list(dict.fromkeys([*row.get('guids', ()), *data.get('guids', ())]))
    result['scores'] = dict(data.get('scores', {}), **row.get('scores', {}))
    return result


def _valid_timestamp(value):
    # Comparisons do not coerce huge integers to floats; NaN/inf also fail.
    return type(value) in (float, int) and 0 <= value <= 100_000_000_000


def _safe_cache_payload(payload):
    """Bound and filter an entry restored from local storage before reusing or saving."""
    if not isinstance(payload, dict) or not payload:
        return {}
    keys = ('Response', 'Type', 'Title', 'Year', 'imdbID', 'Plot', 'Genre', 'imdbRating')
    limits = (10, 10, 400, 20, 20, 4000, 1000, 20)
    safe = {key: _text(payload.get(key), limit) for key, limit in zip(keys, limits)}
    ratings = payload.get('Ratings')
    if isinstance(ratings, list):
        safe['Ratings'] = [
            {'Source': _text(r.get('Source'), 40), 'Value': _text(r.get('Value'), 20)}
            for r in ratings[:30]
            if isinstance(r, dict)
        ]
    return safe


def _contains_reflected_key(payload, key):
    # Exclude structured year, ID, rating and response flags from this check.
    # Free text is conservatively omitted if it contains the exact credential:
    # there is no reliable way to distinguish a reflection from a coincidental
    # match in a remote title or synopsis.
    return any(
        key in payload.get(field, '') for field in ('Title', 'Plot', 'Genre') if isinstance(payload.get(field), str)
    )


class OmdbMetadata:
    """Optional bounded background enrichment. No key means no IO or cache reads."""

    def __init__(self, api_key, cache_path, *, opener=None, clock=time.time, monotonic=time.monotonic):
        self._key = (
            api_key.strip() if isinstance(api_key, str) and re.fullmatch(r'[A-Za-z0-9]{4,64}', api_key.strip()) else ''
        )
        self._path = Path(cache_path)
        self._clock = clock
        self._monotonic = monotonic
        self._open = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirect()).open
        self._lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._persist_lock = threading.Lock()
        self._cancelled = False
        self._entries = {}
        self._start = None
        self._requests = 0
        self._disabled = False
        if self._key:
            try:
                if not self._path.is_symlink() and self._path.stat().st_size <= MAX_CACHE:
                    payload = load_session(self._path)
                    entries = payload.get('entries')
                    if isinstance(entries, dict):
                        unsafe = False
                        for key, val in list(entries.items())[:CACHE_ROWS]:
                            if (
                                not re.fullmatch(r'[0-9a-f]{64}', key)
                                or not isinstance(val, dict)
                                or not _valid_timestamp(val.get('at'))
                                or not isinstance(val.get('data'), dict)
                            ):
                                continue
                            data = _safe_cache_payload(val['data'])
                            if _contains_reflected_key(data, self._key):
                                unsafe = True
                                continue
                            self._entries[key] = {'at': val['at'], 'data': data}
                        if unsafe:
                            self._store()
            except (OSError, ValueError, RecursionError, OverflowError):
                pass

    def discard(self):
        """Cancel this refresher and remove its online cache without waiting for HTTP."""
        with self._persist_lock:
            self._cancelled = True
            try:
                self._path.unlink(missing_ok=True)
            except OSError:
                pass

    def _store(self):
        # Serialize cache commits with sign-out/config changes, not with HTTP.
        with self._persist_lock:
            if self._cancelled:
                return
            try:
                while len(self._entries) > CACHE_ROWS or len(json.dumps(self._entries).encode()) > MAX_CACHE - 64:
                    self._entries.pop(next(iter(self._entries)))
                save_session(self._path, {'entries': self._entries})
            except (OSError, ValueError):
                pass

    def _fetch(self, query):
        if self._cancelled:
            return _CANCELLED
        request = urllib.request.Request(
            OMDB_ENDPOINT + '?' + urllib.parse.urlencode(dict(query, apikey=self._key, r='json', plot='short')),
            headers={'Accept': 'application/json', 'User-Agent': 'Nachtzaal-Marquee'},
        )
        with self._open(request, timeout=REQUEST_TIMEOUT) as response:
            if response.geturl().split('?', 1)[0] != OMDB_ENDPOINT:
                return None
            raw = bytearray()
            start = self._monotonic()
            while True:
                chunk = response.read1(min(16384, MAX_REPLY + 1 - len(raw)))
                raw.extend(chunk)
                if len(raw) > MAX_REPLY or self._monotonic() - start > REQUEST_TIMEOUT:
                    return None
                if not chunk:
                    break
            payload = json.loads(raw)
        return payload if isinstance(payload, dict) else None

    def _cached(self, row, digest, query, now):
        """Called under the cache lock; None denotes a miss."""
        entry = self._entries.get(digest, {})
        timestamp = entry.get('at')
        payload = entry.get('data')
        if _valid_timestamp(timestamp) and isinstance(payload, dict):
            age = now - timestamp
            ttl = CACHE_TTL if payload else MISS_TTL
            if 0 <= age < ttl:
                if not payload:
                    return row.copy()
                parsed = _parse_omdb(payload, query)
                if parsed and not _contains_reflected_key(payload, self._key):
                    return _merge(row, parsed)
        return None

    def enrich(self, row):
        if self._cancelled or not self._key or not (query := _query(row)):
            return row.copy()
        digest = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()
        with self._lock:
            if self._cancelled:
                return row.copy()
            cached = self._cached(row, digest, query, self._clock())
            if cached is not None:
                return cached
        # Serialize actual outbound requests without blocking unrelated cache hits.
        with self._request_lock:
            with self._lock:
                now = self._clock()
                if self._cancelled:
                    return row.copy()
                cached = self._cached(row, digest, query, now)
                if cached is not None:
                    return cached
                if self._start is None:
                    self._start = self._monotonic()
                if self._disabled or self._requests >= SCAN_REQUESTS or self._monotonic() - self._start >= SCAN_BUDGET:
                    return row.copy()
                # Admission is synchronized with discard. A request already
                # admitted may finish, but no queued request is sent after opt-out.
                with self._persist_lock:
                    if self._cancelled:
                        return row.copy()
                    self._requests += 1
            started = self._monotonic()
            status = 'ok'
            http_status = None
            try:
                response = self._fetch(query)
                if response is _CANCELLED:
                    status = None
                    return row.copy()
                if response is None:
                    status = 'response'
                    self._disabled = True
                    return row.copy()
                result = _parse_omdb(response, query)
                if response.get('Response') != 'True' and response.get('Error') not in (
                    'Movie not found!',
                    'Incorrect IMDb ID.',
                ):
                    status = 'response'
                    self._disabled = True
                    return row.copy()
            except (OSError, ValueError, UnicodeError, RecursionError, http.client.HTTPException) as error:
                status, http_status = failure_category(error)
                # Never propagate URL/API key, exception text, or the upstream response.
                self._disabled = True
                return row.copy()
            finally:
                if status is not None:
                    beta_log.emit(
                        'provider.request',
                        provider='omdb',
                        operation='metadata',
                        result=status,
                        http=http_status,
                        ms=max(0, round((self._monotonic() - started) * 1000)),
                    )
            if self._cancelled:
                return row.copy()
            # Retain only fields that the parser consumes, never URLs, posters, or credentials.
            if result:
                data = {
                    'Response': 'True',
                    'Type': query['type'],
                    'Title': result.get('title', ''),
                    'Year': str(result.get('year', '')),
                    'imdbID': result['guids'][0].removeprefix('imdb://'),
                    'Plot': result.get('overview', ''),
                    'Genre': ', '.join(result.get('genres', ())),
                    'imdbRating': result.get('scores', {}).get('IMDb', ''),
                    'Ratings': [
                        {
                            'Source': 'Rotten Tomatoes',
                            'Value': result.get('scores', {}).get('Rotten Tomatoes (OMDb)', ''),
                        }
                    ],
                }
            else:
                data = {}
            if _contains_reflected_key(data, self._key):
                return row.copy()
            with self._lock:
                if self._cancelled:
                    return row.copy()
                self._entries.pop(digest, None)
                self._entries[digest] = {'at': now, 'data': data}
                self._store()
            return row.copy() if self._cancelled else _merge(row, result)
