"""Jellyfin transport; tokens stay out of URLs, logs, browser storage and git."""

import json, os, re, secrets, tempfile, uuid, threading, time, urllib.error, urllib.parse as ur, urllib.request as rq
from collections import OrderedDict
from pathlib import Path
from .artwork import scope_for, shared_cache
from .i18n import UserMessage
from .version import APP_NAME, APP_VERSION, DEVICE_NAME
from .cast_portrait import cast_source, circular_png
from base64 import b64decode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import beta_log

TICKS = 10_000_000
_MISSING_PORTRAIT = b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII='
)


def base_url(s):
    u = ur.urlsplit(s.strip().rstrip('/'))
    if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password or u.fragment or u.query:
        raise UserMessage('Gebruik het volledige http(s)-adres van je mediaserver.')
    if any(c.isspace() for c in s.strip()):
        raise UserMessage('Een serveradres bevat geen spaties.')
    return u.geturl()


def config_path():
    # Keep the existing directory so an upgrade does not unpair servers or reset settings.
    return Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'marquee-beelink' / 'session.json'


def save_session(p, data):
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix='.session-')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_session(p):
    try:
        if p.is_symlink() or p.stat().st_mode & 0o077:
            raise ValueError('Onveilige sessierechten; gebruik chmod 600 op session.json.')
        data = json.loads(p.read_text())
        if not isinstance(data, dict):
            raise ValueError('Ongeldige sessie.')
        if data.get('server'):
            base_url(data['server'])
        return data
    except FileNotFoundError:
        return {}


def account_session(data, provider):
    """Validate persisted account fields before they reach clients or caches."""
    required = {'jellyfin': ('server', 'uid', 'token'), 'plex': ('server', 'token')}.get(provider)
    if required is None:
        raise ValueError('Onbekend sessietype.')
    if not isinstance(data, dict):
        raise ValueError('Ongeldige sessie.')
    if not data:
        return data
    if any(not isinstance(data.get(key), str) or not data[key] or len(data[key]) > 8192 for key in required):
        raise ValueError('Ongeldige sessie.')
    base_url(data['server'])
    for key in ('device', 'name'):
        if key in data and (not isinstance(data[key], str) or len(data[key]) > 1024):
            raise ValueError('Ongeldige sessie.')
    if any(c in data['token'] for c in ('\x00', '\r', '\n', '"')):
        raise ValueError('Ongeldige sessie.')
    return data


class RejectRedirect(rq.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    art_provider = 'jellyfin'

    def __init__(self, server, uid='', token='', device=None):
        self.base = base_url(server)
        self.uid = uid
        self.token = token
        self.device = device or str(uuid.uuid4())
        self.open = rq.build_opener(rq.ProxyHandler({}), RejectRedirect()).open

    def request(self, path, params=None, data=None, method=None, headers=None, timeout=18):
        if not path.startswith('/') or path.startswith('//') or '?' in path or '..' in path.split('/'):
            raise ValueError('Invalid server path')
        url = self.base + path + ('?' + ur.urlencode(params) if params else '')
        auth = f'MediaBrowser Client="{APP_NAME}", Device="{DEVICE_NAME}", DeviceId="{self.device}", Version="{APP_VERSION}"'
        if any(x in (self.token + self.device) for x in ('\r', '\n', '"')):
            raise ValueError('Ongeldige sessie-authenticatie.')
        if self.token:
            auth += ', Token="' + self.token + '"'
        h = {'Authorization': auth, 'Accept': 'application/json'}
        if data is not None:
            h['Content-Type'] = 'application/json'
        h.update(headers or {})
        return beta_log.open_request(
            self.open,
            rq.Request(url, method=method, headers=h, data=json.dumps(data).encode() if data is not None else None),
            timeout=timeout,
            provider=self.art_provider,
            path=path,
        )

    def json(self, *a, **k):
        with self.request(*a, **k) as r:
            raw = r.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise UserMessage('Antwoord te groot.')
            return json.loads(raw) if raw else {}

    def login(self, name, pw):
        r = self.json('/Users/AuthenticateByName', data={'Username': name, 'Pw': pw})
        self.uid = r['User']['Id']
        self.token = r['AccessToken']
        return {
            'server': self.base,
            'uid': self.uid,
            'token': self.token,
            'device': self.device,
            'name': r['User']['Name'],
        }

    def end_session(self):
        # Jellyfin invalidates the credential authenticating this request.
        with self.request('/Sessions/Logout', method='POST', timeout=4) as response:
            if response.status != 204:
                raise OSError('Jellyfin did not confirm logout')

    def views(self):
        return self.json('/UserViews', {'UserId': self.uid}).get('Items', [])

    def items(self, *, timeout=18, **params):
        return self.json(
            '/Items',
            dict(
                UserId=self.uid,
                Fields='Overview,PrimaryImageAspectRatio,RunTimeTicks,Genres,DateCreated,ProviderIds',
                EnableUserData='true',
                **params,
            ),
            timeout=timeout,
        )

    def detail(self, id, *, timeout=18):
        return self.json('/Items/' + quoteid(id), {'UserId': self.uid}, timeout=timeout)

    def resume(self):
        return self.json(
            '/UserItems/Resume',
            {'UserId': self.uid, 'Limit': 30, 'MediaTypes': 'Video', 'Fields': 'Overview', 'EnableImages': 'true'},
        ).get('Items', [])

    def latest(self):
        return self.json(
            '/Items/Latest',
            {
                'UserId': self.uid,
                'Limit': 24,
                'IncludeItemTypes': 'Movie,Episode',
                'GroupItems': 'false',
                'Fields': 'Overview',
            },
        )

    def playback_sources(self, id, *, timeout=18):
        r = self.json(
            '/Items/' + quoteid(id) + '/PlaybackInfo',
            {'UserId': self.uid},
            data={
                'UserId': self.uid,
                'EnableDirectPlay': True,
                'EnableDirectStream': False,
                'EnableTranscoding': False,
                'IsPlayback': True,
            },
            timeout=timeout,
        )
        if not r.get('MediaSources'):
            raise UserMessage('Geen rechtstreeks afspeelbare bron ontvangen.')
        return r.get('PlaySessionId', ''), r['MediaSources']

    def playback(self, id):
        sid, sources = self.playback_sources(id)
        m = sources[0]
        if m.get('Protocol', 'File') not in ('File', 'Http'):
            raise UserMessage('Dit type videobron wordt niet ondersteund.')
        return sid, m


def quoteid(s):
    s = str(s)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', s):
        raise UserMessage('Ongeldig item.')
    return s


def artwork_asset_path(path):
    return (
        isinstance(path, str)
        and bool(re.fullmatch(r'/library/metadata/[A-Za-z0-9_-]+/(?:thumb|art|banner)(?:/[A-Za-z0-9_.-]+)?', path))
        and '..' not in path.split('/')
    )


def aggregate_count(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,10}', value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 2147483647 else None


def jellyfin_played(item):
    data = item.get('UserData') or {}
    if not isinstance(data, dict):
        return False
    if item.get('Type') not in ('Series', 'Season'):
        return bool(data.get('Played'))
    if data.get('Played') is not True:
        return False
    for source in (data, item):
        if source.get('UnplayedItemCount') is not None and aggregate_count(source['UnplayedItemCount']) != 0:
            return False
    # Series ChildCount counts seasons, not episodes.
    for field in ('RecursiveItemCount', 'ChildCount'):
        if item.get(field) is not None and not aggregate_count(item[field]):
            return False
    if data.get('PlayedPercentage') is not None:
        percent = data['PlayedPercentage']
        if type(percent) not in (int, float) or percent != 100:
            return False
    return True


def rows(items):
    result = []
    for i in items:
        if not i.get('Id'):
            continue
        d = i.get('UserData') if isinstance(i.get('UserData'), dict) else {}
        ticks = i.get('RunTimeTicks') or 0
        typ = i.get('Type', '')
        extra = ''
        series_title = ''
        episode_code = ''
        if typ == 'Episode':
            sea = i.get('ParentIndexNumber')
            ep = i.get('IndexNumber')
            episode_code = f'S{sea} · E{ep}' if sea is not None and ep is not None else ''
            series_title = i.get('SeriesName') or ''
            extra = episode_code + ('   ' + series_title if series_title else '')
        else:
            extra = ' · '.join(
                str(x) for x in [i.get('ProductionYear'), str(round(ticks / TICKS / 60)) + ' min' if ticks else ''] if x
            )
        series_id = i.get('SeriesId')
        valid_series = (
            typ == 'Episode' and isinstance(series_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', series_id)
        )
        own_primary = (i.get('ImageTags') or {}).get('Primary')
        poster_id = i['Id'] if own_primary else i.get('SeriesId') or i['Id']
        poster_ver = own_primary or i.get('SeriesPrimaryImageTag') or ''
        back_id = i.get('ParentBackdropItemId') or i['Id']
        back_tags = (
            i.get('ParentBackdropImageTags') if i.get('ParentBackdropItemId') else i.get('BackdropImageTags')
        ) or []
        back_ver = back_tags[0] if isinstance(back_tags, list) and back_tags else ''
        result.append(
            dict(
                id=quoteid(i['Id']),
                title=i.get('Name', 'Onbekend'),
                type=typ,
                sub=extra,
                seriesTitle=series_title,
                episodeCode=episode_code,
                overview=i.get('Overview', ''),
                progress=min(1.0, (d.get('PlaybackPositionTicks') or 0) / ticks) if ticks else 0.0,
                ticks=str(d.get('PlaybackPositionTicks') or 0),
                played=jellyfin_played(i),
                imgId=quoteid(poster_id),
                backdropId=quoteid(back_id),
                posterVersion=poster_ver,
                backdropVersion=back_ver,
            )
        )
        if valid_series:
            result[-1].update(seriesImgId=series_id, seriesPosterVersion=i.get('SeriesPrimaryImageTag') or '')
    return result


class Relay:
    """Only forwards allowlisted images and one-use playback handles to the configured origin.
    A range-preserving local relay keeps bearer tokens out of Qt URLs / process args."""

    def __init__(self, client, art_cache=None):
        self.art = shared_cache() if art_cache is None else art_cache
        self.art_scope = scope_for(client)
        self.client = client
        self.cap = secrets.token_urlsafe(28)
        self.assets = {}
        self.presentation = OrderedDict()
        self.streams = {}
        self.lock = threading.Lock()
        relay = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def missing_portrait(self):
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', str(len(_MISSING_PORTRAIT)))
                self.send_header('Cache-Control', 'private, no-store')
                self.end_headers()
                self.wfile.write(_MISSING_PORTRAIT)

            def do_HEAD(self):
                self.serve(True)

            def do_GET(self):
                self.serve(False)

            def serve(self, head=False):
                request_url = ur.urlsplit(self.path)
                path = request_url.path.split('/')
                if len(path) != 4 or not secrets.compare_digest(path[1], relay.cap):
                    self.send_error(404)
                    return
                kind, id = path[2:]
                try:
                    if kind in ('poster', 'backdrop', 'episode'):
                        if kind == 'episode' and relay.client.art_provider != 'jellyfin':
                            self.send_error(404)
                            return
                        path = (
                            '/Items/' + quoteid(id) + '/Images/' + ('Backdrop/0' if kind == 'backdrop' else 'Primary')
                        )
                        par = {'maxWidth': {'poster': 380, 'episode': 960, 'backdrop': 1500}[kind], 'quality': 82}
                        version = ur.parse_qs(request_url.query).get('v', [''])[0]
                        if version and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', version):
                            par['tag'] = version
                    elif kind in ('asset', 'part', 'cast', 'castfull'):
                        with relay.lock:
                            path = relay.assets.get((kind, id), '')
                        if not path:
                            self.send_error(404)
                            return
                        par = {}
                        if kind in ('cast', 'castfull'):
                            if head or self.headers.get('Range'):
                                self.send_error(405)
                                return
                            photo = cast_source(path)
                            if not photo or relay.client.art_provider != 'plex':
                                self.send_error(404)
                                return
                            if photo.startswith('https://'):
                                path = '/photo/:/transcode'
                                par = dict(
                                    url=photo,
                                    width=400 if kind == 'castfull' else 192,
                                    height=540 if kind == 'castfull' else 192,
                                    minSize=1,
                                )
                    elif kind == 'play':
                        with relay.lock:
                            pair = relay.streams.get(id)
                        if not pair:
                            self.send_error(404)
                            return
                        iid, src = pair
                        path = '/Videos/' + quoteid(iid) + '/stream'
                        par = {'Static': 'true', 'MediaSourceId': src}
                    else:
                        self.send_error(404)
                        return
                    if (
                        not head
                        and not self.headers.get('Range')
                        and kind in ('poster', 'backdrop', 'episode', 'asset', 'cast', 'castfull')
                    ):
                        entry = relay.art.get(relay.client, relay.art_scope, path, par)
                        if kind == 'cast':
                            try:
                                data = circular_png(entry.data)
                            except ValueError:
                                self.missing_portrait()
                                return
                            self.send_response(200)
                            self.send_header('Content-Type', 'image/png')
                            self.send_header('Content-Length', str(len(data)))
                            self.send_header('Cache-Control', 'private, no-store')
                            self.end_headers()
                            self.wfile.write(data)
                            return
                        if kind == 'asset' and relay.client.art_provider == 'plex':
                            with relay.lock:
                                relay.presentation.pop(id, None)
                                if entry.presentation_ok and re.fullmatch(
                                    r'/library/metadata/[0-9]+/(?:thumb|art)/[0-9]+', path
                                ):
                                    relay.presentation[id] = path
                                    if len(relay.presentation) > 768:
                                        relay.presentation.popitem(last=False)
                        self.send_response(200)
                        self.send_header('Content-Type', entry.mime)
                        self.send_header('Content-Length', str(len(entry.data)))
                        self.send_header('Cache-Control', 'private, no-store')
                        self.end_headers()
                        self.wfile.write(entry.data)
                        return
                    headers = {'Accept': '*/*'}
                    if self.headers.get('Range'):
                        headers['Range'] = self.headers['Range']
                    with relay.client.request(
                        path, par, method='HEAD' if head else 'GET', headers=headers, timeout=25
                    ) as r:
                        self.send_response(r.status)
                        for k in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges', 'Cache-Control'):
                            if k in r.headers:
                                self.send_header(k, r.headers[k])
                        self.end_headers()
                        if not head:
                            while chunk := r.read(128 * 1024):
                                self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except urllib.error.HTTPError as e:
                    e.close()
                    if kind in ('cast', 'castfull') and not head and e.code in (404, 410):
                        try:
                            self.missing_portrait()
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                        return
                    if e.code in (401, 403) and kind == 'asset':
                        with relay.lock:
                            relay.presentation.clear()
                    try:
                        self.send_error(e.code)
                    except OSError:
                        pass
                except Exception:
                    try:
                        self.send_error(502)
                    except OSError:
                        pass

        self.http = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def url(self, kind, id, version=''):
        suffix = (
            '?' + ur.urlencode({'v': version})
            if kind in ('poster', 'backdrop', 'episode')
            and isinstance(version, str)
            and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', version)
            else ''
        )
        return f'http://127.0.0.1:{self.http.server_port}/{self.cap}/{kind}/{id}' + suffix

    def asset(self, path, kind='asset'):
        if not isinstance(path, str):
            return ''
        # A part handle cannot be replayed as artwork. Only accept documented image routes
        # and never register arbitrary URLs, query strings, tokens, or container metadata.
        if kind == 'asset':
            if not artwork_asset_path(path):
                return ''
        elif kind in ('cast', 'castfull'):
            if self.client.art_provider != 'plex' or not cast_source(path):
                return ''
        elif kind == 'part':
            if not path.startswith('/library/parts/') or '?' in path or '..' in path.split('/'):
                return ''
        else:
            return ''
        import hashlib

        key = hashlib.sha256(path.encode()).hexdigest()[:32]
        with self.lock:
            self.assets[(kind, key)] = path
            if kind in ('cast', 'castfull'):
                photos = [k for k in self.assets if k[0] in ('cast', 'castfull')]
                for k in photos[:-256]:
                    self.assets.pop(k, None)
        return self.url(kind, key)

    def presented_asset(self, source):
        # Only the current private Relay can attest that a versioned artwork response
        # was decoded, authenticated, and permitted to remain in the open screen.
        prefix = self.url('asset', '')
        if not isinstance(source, str) or not source.startswith(prefix):
            return ''
        with self.lock:
            return self.presentation.get(source[len(prefix) :], '')

    def stream(self, id, src):
        key = secrets.token_urlsafe(18)
        with self.lock:
            self.streams = {key: (id, src)}
        return self.url('play', key)

    def close(self):
        with self.lock:
            self.streams.clear()
            self.presentation.clear()
        self.http.shutdown()
        self.http.server_close()
