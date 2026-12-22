"""Read-only, bounded credits from the configured library and public Plex profile."""

import html
import http.client
import json
import re
import time
import unicodedata
from urllib.parse import unquote, urlsplit
from .cast_portrait import cast_cdn_url


def clean(val, limit=120):
    return ' '.join(val.split())[:limit] if isinstance(val, str) else ''


def parse_public_page(raw, name, original_photo, url):
    # The slug is only for lookup. Require both the exact name and the exact
    # Plex portrait identity to avoid joining records of people with the same name.
    photo = cast_cdn_url(original_photo)
    if not photo:
        return {}
    image_id = urlsplit(photo).path.rsplit('/', 1)[-1]
    for script in re.findall(
        r'<script\b[^>]*\btype=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.I | re.S
    )[:16]:
        try:
            p = json.loads(script)
        except (ValueError, TypeError):
            continue
        if not isinstance(p, dict) or p.get('@type') != 'Person' or clean(p.get('name')).casefold() != name.casefold():
            continue
        public_image = str(p.get('image') or '')
        if image_id not in unquote(public_image) or urlsplit(public_image).hostname != 'images.plex.tv':
            continue
        if str(p.get('url') or '').rstrip('/') not in (url, urlsplit(url).path):
            continue
        birthday = clean(p.get('birthDate'), 16)
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', birthday):
            birthday = ''
        jobs = p.get('jobTitle') or []
        if isinstance(jobs, list):
            jobs = ' · '.join(filter(None, (clean(j, 45) for j in jobs[:4])))
        return dict(
            bio=html.unescape(clean(p.get('description'), 1800)), birth=birthday, jobs=clean(jobs), publicUrl=url
        )
    return {}


def public_profile(name, photo):
    if not cast_cdn_url(photo):
        return {}
    slug = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii').lower()
    slug = re.sub(r'[^a-z0-9]+', '-', slug).strip('-')
    if not slug or len(slug) > 100:
        return {}
    path = '/person/' + slug
    url = 'https://watch.plex.tv' + path
    conn = http.client.HTTPSConnection('watch.plex.tv', timeout=10)
    try:
        # A public read only; never send a Plex session or cookies here.
        conn.request(
            'GET', path, headers={'Accept': 'text/html', 'Accept-Encoding': 'identity', 'User-Agent': 'Marquee'}
        )
        with conn.getresponse() as r:
            if r.status != 200 or not str(r.getheader('Content-Type', '')).startswith('text/html'):
                return {}
            cap = 2_000_000
            raw = r.read(cap + 1)
            if len(raw) > cap:
                return {}
        return parse_public_page(raw.decode('utf-8', 'replace'), name, photo, url)
    except (OSError, http.client.HTTPException, ValueError):
        return {}
    finally:
        conn.close()


def library_credits(client, actor_id, name):
    actor_id = str(actor_id)
    if not re.fullmatch(r'[0-9]{1,24}', actor_id):
        return []
    results = []
    seen = set()
    deadline = time.monotonic() + 12
    libraries = client.libraries()
    for library in libraries[:12]:
        key = str(library.get('key', ''))
        kind = library.get('type')
        if kind not in ('movie', 'show') or not re.fullmatch(r'[0-9]{1,16}', key):
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0 or len(results) >= 72:
            break
        try:
            page = client.browse(
                '/library/sections/' + key + '/all',
                {'actor': actor_id, 'includeGuids': '1', 'X-Plex-Container-Start': 0, 'X-Plex-Container-Size': 36},
                timeout=min(4, remaining),
            )
        except (OSError, ValueError):
            continue
        for item in (page.get('Metadata') or [])[:36]:
            if item.get('type') not in ('movie', 'show'):
                continue
            for row in client.convert([item]):
                if row['id'] in seen:
                    continue
                seen.add(row['id'])
                role = next(
                    (
                        clean(r.get('role'))
                        for r in (item.get('Role') or [])
                        if isinstance(r, dict)
                        and (str(r.get('id')) == actor_id or clean(r.get('tag')).casefold() == name.casefold())
                    ),
                    '',
                )
                row['creditRole'] = role
                results.append(row)
    results.sort(key=lambda r: (-(r.get('year') or 0), r.get('title', '').casefold()))
    return results[:72]
