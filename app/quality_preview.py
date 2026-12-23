"""Small, read-only media previews; unlike playback resolution this never starts a play session."""

import re
import threading
import time
from collections import OrderedDict

from .core import jellyfin_played, quoteid
from .plex import plex_complete, plex_ratings
from .cast_portrait import cast_cdn_url
from .subtitle_choice import choices as subtitle_choices
from .quality import identity, matches, same_video, media_video, number, truth

TIMEOUT = 3
AUDIO = {
    'ac3': 'Dolby Digital',
    'eac3': 'Dolby Digital+',
    'truehd': 'TrueHD',
    'dca': 'DTS',
    'dts': 'DTS',
    'aac': 'AAC',
    'opus': 'Opus',
    'flac': 'FLAC',
    'mp3': 'MP3',
    'mp2': 'MP2',
    'alac': 'ALAC',
    'vorbis': 'Vorbis',
}
# FFprobe names the High Resolution Audio profile "DTS-HD HRA". Providers
# can spell it out or use the shorter DTS-HD HR form.
DTS_HD_HR = re.compile(r'\bdts[ -]+hd\s+hra?\b|\bhigh resolution(?: audio)?\b')
VIDEO = {'h264': 'H.264', 'avc': 'H.264', 'h265': 'HEVC', 'hevc': 'HEVC', 'av1': 'AV1', 'vp9': 'VP9'}


def audio_label(codec, layout, channels, profile):
    codec = str(codec or '').lower()
    profile = str(profile or '').lower()
    label = AUDIO.get(codec, 'PCM' if codec.startswith('pcm_') else '')
    if codec in ('dts', 'dca') and ('master audio' in profile or 'dts-hd ma' in profile or profile == 'ma'):
        label = 'DTS-HD MA'
    elif codec in ('dts', 'dca') and DTS_HD_HR.search(profile):
        label = 'DTS-HD HR'
    if 'atmos' in profile:
        label = (label + ' Atmos').strip()
    match = re.fullmatch(r'(?:stereo|(mono)|([1-9]\.[01])(?:\(.*\))?)', str(layout or '').lower())
    channels = number(channels)
    surround = (
        (match[2] or ('mono' if match[1] else 'stereo'))
        if match
        else ({1: 'mono', 2: 'stereo'}.get(channels, f'{channels} kan.') if 0 < channels <= 32 else '')
    )
    return ' '.join(x for x in (label, surround) if x)


def _preview_audio(provider, stream):
    plex = provider == 'plex'
    codec = str(stream.get('codec' if plex else 'Codec') or '').casefold()
    hint = ' '.join(
        str(stream.get(k) or '')
        for k in (
            'profile',
            'Profile',
            'displayTitle',
            'extendedDisplayTitle',
            'DisplayTitle',
            'title',
            'Title',
            'audioProfile',
            'AudioProfile',
        )
    ).casefold()
    channels = number(stream.get('channels' if plex else 'Channels'))
    atmos = 'atmos' in hint or truth(stream.get('IsAtmos'))
    dtsx = bool(re.search(r'\bdts\s*[:\-‑]\s*x\b', hint)) or truth(stream.get('IsDTSX'))
    if codec in ('truehd', 'mlp'):
        rank, label = (110, 'Dolby Atmos') if atmos else (95, 'Dolby TrueHD')
    elif codec in ('dts', 'dca', 'dtshd', 'dts-hd', 'dtsx'):
        if dtsx or codec == 'dtsx':
            rank, label = 105, 'DTS-X'
        elif 'master audio' in hint or 'dts-hd ma' in hint or hint.startswith('ma '):
            rank, label = 90, 'DTS-HD MA'
        elif DTS_HD_HR.search(hint):
            rank, label = 73, 'DTS-HD HR'
        elif 'dts-hd' in hint or codec in ('dtshd', 'dts-hd'):
            rank, label = 73, 'DTS-HD'
        else:
            rank, label = 48, 'DTS'
    elif codec in ('eac3', 'ec-3'):
        rank, label = (100, 'Dolby Atmos') if atmos else (58, 'Dolby Digital Plus')
    elif codec in ('ac3', 'ac-3'):
        rank, label = 45, 'Dolby Digital'
    elif codec.startswith('pcm') or codec in ('flac', 'alac'):
        rank, label = 78, AUDIO.get(codec, 'PCM')
    elif codec in AUDIO:
        rank, label = 30, AUDIO[codec]
    else:
        rank, label = 0, ''
    return rank, channels, label


def _quality_hint(v, size, hdr, stream, audio):
    hints = ' '.join(
        str(stream.get(k) or '')
        for k in ('VideoRangeType', 'videoDynamicRange', 'displayTitle', 'extendedDisplayTitle', 'DisplayTitle')
    ).casefold()
    if hdr == 'Dolby Vision':
        range_name = hdr
    elif (
        hdr == 'HDR10+'
        or 'hdr10+' in hints
        or 'hdr10plus' in hints
        or truth(stream.get('HDR10PlusPresent', stream.get('hdr10PlusPresent')))
    ):
        range_name = 'HDR10+'
    elif hdr == 'HDR10' or 'hdr10' in hints or re.search(r'\bhdr10\b', hints):
        range_name = 'HDR10'
    elif hdr == 'HDR (PQ)' or 'hdr' in hints:
        range_name = 'HDR'
    else:
        range_name = hdr
    size = '2160p' if size == '4K' else size
    rank, channels, label = max(audio, default=(0, 0, ''))
    hdr_rank = {'Dolby Vision': 5, 'HDR10+': 4, 'HDR10': 3, 'HDR': 2, 'HLG': 2, 'SDR': 1}.get(range_name, 0)
    return (v.width * v.height, hdr_rank, rank, channels), [
        dict(kind=kind, text=text) for kind, text in (('size', size), ('range', range_name), ('sound', label)) if text
    ]


def variants(provider, item, badge_variants=None):
    plex = provider == 'plex'
    media = item.get('Media' if plex else 'MediaSources') or []
    if not plex and not media and item.get('MediaStreams'):
        media = [item]
    result = []
    for m in media:
        if plex:
            parts = m.get('Part') or [{}]
            # Do not merge audio and video from separate parts into a fictitious version.
            tracks = [p.get('Stream') or [] for p in parts]
        else:
            if m.get('Type') == 'Placeholder' or m.get('Protocol') == 'LiveTV':
                continue
            tracks = [m.get('MediaStreams') or []]
        for streams in tracks:
            v = media_video(provider, m, streams)
            video = next(
                (
                    s
                    for s in streams
                    if (
                        str(s.get('streamType')) == '1'
                        if plex
                        else s.get('Type') == 'Video' and not s.get('IsAttachedPic') and not s.get('IsExternal')
                    )
                ),
                {},
            )
            if v.width > 4096 or v.height > 2160:
                size = (
                    f'{v.width}×{v.height}'
                    if v.width and v.height
                    else f'{v.height}p'
                    if v.height
                    else f'{v.width}px breed'
                )
            elif v.width >= 3600 or v.height >= 2000:
                size = '4K'
            elif v.width >= 1800 or v.height >= 1000:
                size = '1080p' if v.width <= 1920 and v.height <= 1080 else f'{v.height}p'
            elif v.width >= 1200 or v.height >= 700:
                size = '720p' if v.width <= 1280 and v.height <= 720 else f'{v.height}p'
            else:
                size = f'{v.height}p' if v.height else ''
            hdr = v.hdr
            vr = str(video.get('VideoRangeType') or '').lower()
            if (
                truth(video.get('DOVIPresent'))
                or truth(video.get('IsDolbyVision'))
                or vr.startswith(('dovi', 'dolbyvision'))
            ):
                hdr = 'Dolby Vision'
            elif (
                hdr == 'HDR10'
                and 'hdr10' not in vr
                and str(video.get('ColorTransfer') or video.get('colorTrc')).lower() == 'smpte2084'
            ):
                hdr = 'HDR (PQ)'
            audio = []
            audio_tiers = []
            for s in streams:
                if not (str(s.get('streamType')) == '2' if plex else s.get('Type') == 'Audio'):
                    continue
                a = audio_label(
                    s.get('codec') if plex else s.get('Codec'),
                    s.get('audioChannelLayout') if plex else s.get('ChannelLayout'),
                    s.get('channels') if plex else s.get('Channels'),
                    s.get('profile') if plex else s.get('Profile'),
                )
                if not s.get('IsExternal'):
                    audio_tiers.append(_preview_audio(provider, s))
                if a and a not in audio:
                    audio.append(a)
            if not audio_tiers and plex:
                audio_tiers.append(
                    _preview_audio(provider, dict(codec=m.get('audioCodec'), channels=m.get('audioChannels')))
                )
            if badge_variants is not None:
                badge_variants.append(_quality_hint(v, size, hdr, video, audio_tiers))
            if not audio and plex:
                a = audio_label(m.get('audioCodec'), '', m.get('audioChannels'), '')
                if a:
                    audio.append(a)
            bits = [x for x in (size or VIDEO.get(v.codec, ''), hdr, ' / '.join(audio[:2])) if x]
            if bits:
                s = ' · '.join(bits) + (f' +{len(audio) - 2}' if len(audio) > 2 else '')
                if s not in result:
                    result.append(s)
    return result


def _detail(cat, rid):
    return cat.c.detail_native(rid, timeout=TIMEOUT) if cat.kind == 'plex' else cat.c.detail(rid, timeout=TIMEOUT)


def _sample(cat, rid):
    if cat.kind == 'plex':
        obj = cat.c.browse(
            '/library/metadata/' + rid + '/allLeaves',
            {'X-Plex-Container-Start': 0, 'X-Plex-Container-Size': 1},
            timeout=TIMEOUT,
        )
        return next((v for v in (obj.get('Metadata') or [])[:1] if v.get('type') == 'episode'), None)
    obj = cat.c.json(
        '/Shows/' + rid + '/Episodes',
        {
            'UserId': cat.c.uid,
            'Limit': 1,
            'Fields': 'MediaSources,MediaStreams',
            'EnableImages': 'false',
            'EnableUserData': 'false',
            'IsMissing': 'false',
        },
        timeout=TIMEOUT,
    )
    return next(
        (v for v in (obj.get('Items') or [])[:1] if v.get('Type') == 'Episode' and v.get('LocationType') != 'Virtual'),
        None,
    )


def detail_facts(provider, item):
    """Display metadata for the selected item only; never combine streams across cuts."""
    plex = provider == 'plex'

    def clean(s, limit=120):
        return ' '.join(s.split())[:limit] if isinstance(s, str) else ''

    def entries(k):
        rows = item.get(k)
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    people = entries('Role' if plex else 'People')
    directors = [
        clean(r.get('tag') if plex else r.get('Name'))
        for r in (entries('Director') if plex else [p for p in people if p.get('Type') == 'Director'])
    ]
    cast = []
    for person in people:
        if not plex and person.get('Type') != 'Actor':
            continue
        name = clean(person.get('tag') if plex else person.get('Name'))
        if not name or any(r['name'] == name for r in cast):
            continue
        photo = clean(person.get('thumb'), 240) if plex else ''
        if not cast_cdn_url(photo) and (
            not re.fullmatch(r'/library/metadata/[A-Za-z0-9_-]+/thumb(?:/[A-Za-z0-9_.-]+)?', photo)
            or '..' in photo.split('/')
        ):
            photo = ''
        actor_id = str(person.get('id', '')) if plex else ''
        cast.append(
            dict(
                name=name,
                role=clean(person.get('role' if plex else 'Role')),
                photo=photo,
                actorId=actor_id if re.fullmatch(r'[0-9]{1,24}', actor_id) else '',
            )
        )
        if len(cast) == 12:
            break
    genres = (
        [clean(r.get('tag'), 48) for r in entries('Genre')]
        if plex
        else [clean(g, 48) for g in (item.get('Genres') or []) if isinstance(g, str)]
    )
    ratings = plex_ratings(item) if plex else {}
    streams = None
    if plex:
        media = entries('Media')
        if len(media) == 1:
            parts = media[0].get('Part') or []
            if len(parts) == 1 and isinstance(parts[0], dict):
                streams = parts[0].get('Stream')
    else:
        media = entries('MediaSources')
        if len(media) == 1:
            streams = media[0].get('MediaStreams')
        elif not media:
            streams = item.get('MediaStreams')
    fmt = {}
    subtitle_options = subtitle_choices(streams) if plex else []
    if isinstance(streams, list):
        v = []
        for r in streams:
            if not isinstance(r, dict):
                continue
            kind = (
                {'1': 'Video', '2': 'Audio', '3': 'Subtitle'}.get(str(r.get('streamType'))) if plex else r.get('Type')
            )
            if kind not in ('Video', 'Audio', 'Subtitle') or r.get('IsAttachedPic'):
                continue
            v.append((kind, r))
        for kind in ('Video', 'Audio', 'Subtitle'):
            rows = [r for k, r in v if k == kind]
            if not rows:
                continue
            r = next((r for r in rows if truth(r.get('selected') if plex else r.get('IsDefault'))), rows[0])
            codec = clean(r.get('codec' if plex else 'Codec'), 30).lower()
            profile = clean(r.get('profile' if plex else 'Profile'), 36)
            lang = clean(r.get('language' if plex else 'DisplayLanguage'), 45)
            if kind == 'Video':
                vid = media_video(provider, media[0] if media else item, [r])
                size = '4K' if vid.width >= 3600 else (str(vid.height) + 'p' if vid.height else '')
                hdr = 'Dolby Vision' if truth(r.get('DOVIPresent') or r.get('IsDolbyVision')) else vid.hdr
                if hdr == 'HDR10' and str(r.get('colorTrc') or '').lower() == 'smpte2084':
                    hdr = 'HDR (PQ)'
                fmt['video'] = ' · '.join(
                    x for x in (size, hdr, ' '.join(x for x in (VIDEO.get(codec, codec.upper()), profile) if x)) if x
                )
            elif kind == 'Audio':
                lab = audio_label(
                    codec,
                    r.get('audioChannelLayout' if plex else 'ChannelLayout'),
                    r.get('channels' if plex else 'Channels'),
                    profile,
                )
                fmt['audio'] = ' · '.join(x for x in (lang, lab or codec.upper()) if x)
            elif kind == 'Subtitle':
                fmt['subtitles'] = ' · '.join(x for x in (lang, codec.upper()) if x)
            if plex and isinstance(r.get('extendedDisplayTitle'), str) and r['extendedDisplayTitle'].strip():
                field = {'Video': 'video', 'Audio': 'audio', 'Subtitle': 'subtitles'}[kind]
                fmt[field] = clean(r['extendedDisplayTitle'], 110)
    if plex:
        watched = plex_complete(item) if item.get('type') in ('show', 'season') else bool(number(item.get('viewCount')))
    else:
        watched = jellyfin_played(item)
    reviews = []
    if plex:
        for r in entries('Review')[:6]:
            text = clean(r.get('text') or r.get('content'), 330)
            if text:
                reviews.append(dict(author=clean(r.get('tag') or r.get('author')), text=text))
    return dict(
        directors=' · '.join(x for x in directors[:4] if x),
        genres=[x for x in genres[:5] if x],
        contentRating=clean(item.get('contentRating' if plex else 'OfficialRating'), 24),
        ratings=ratings,
        cast=cast,
        streams=fmt,
        reviews=reviews,
        subtitleChoices=subtitle_options,
        watched=watched,
    )


def read_preview(catalogs, ids, kind, current=lambda: True):
    """Check listed copies only. A show's evidence is explicitly one labeled episode, not the whole show."""
    labels = []
    original = None
    samples = []
    partial = False
    facts = {}
    badge_variants = []
    for full in ids:
        if not current():
            break
        prefix, _, rid = full.partition('_')
        provider = {'p': 'plex', 'j': 'jellyfin'}.get(prefix)
        cat = catalogs.get(provider)
        if not cat:
            continue
        try:
            rid = quoteid(rid)
            item = _detail(cat, rid)
            ident = identity(provider, item)
            if ident.type not in ({'series', 'show'} if kind == 'Series' else {kind.lower()}):
                continue
            if original is None:
                if full != ids[0]:
                    continue
                original = ident
                if kind in ('Movie', 'Episode'):
                    facts = detail_facts(provider, item)
            elif not (matches(original.ids, ident.ids) if kind == 'Series' else same_video(original, ident)):
                continue
            if not current():
                break
            if kind == 'Series':
                item = _sample(cat, rid)
                if not item:
                    continue
                sample = identity(provider, item)
                rid = quoteid(item.get('ratingKey' if provider == 'plex' else 'Id'))
                coord = (sample.season, sample.episode)
                if samples and samples[0] != coord:
                    continue  # no mix of editions from different sample episodes
                if not samples:
                    samples.append(coord)
                if provider == 'plex' and current():
                    item = _detail(cat, rid)
            data = variants(provider, item, badge_variants)
            if provider == 'jellyfin' and not data and current():
                obj = cat.c.json(
                    '/Items',
                    {
                        'Ids': rid,
                        'UserId': cat.c.uid,
                        'Fields': 'MediaSources,MediaStreams',
                        'EnableImages': 'false',
                        'Limit': 1,
                    },
                    timeout=TIMEOUT,
                )
                data = variants(
                    provider, next((v for v in obj.get('Items', []) if str(v.get('Id')) == rid), {}), badge_variants
                )
            if not data:
                partial = True
            labels.extend(x for x in data if x not in labels)
        except (ValueError, TypeError, KeyError, OSError):
            partial = True
    if not labels:
        return {'scope': 'Kwaliteit niet vermeld', 'labels': [], 'facts': facts}
    if kind == 'Series' and samples:
        sn, en = samples[0]
        scope = ('Voorbeeld S' + str(sn) + ' · E' + str(en)) if sn is not None and en else 'Voorbeeldaflevering'
    else:
        scope = 'Bekende versies' if len(labels) > 1 or partial else 'Bronkwaliteit'
    return {
        'scope': scope,
        'labels': labels[:6],
        'extra': max(0, len(labels) - 6),
        'facts': facts,
        'badges': max(badge_variants, key=lambda entry: entry[0], default=((), []))[1],
    }


class LatestPreview:
    """One running read, one replaceable request, bounded per-account-generation cache."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None
        self.selected = None
        self.running = False
        self.generation = 0
        self.cache = OrderedDict()

    def request(self, key, reader, emit):
        with self.lock:
            self.generation += 1
            self.selected = key
            self.pending = None
            hit = self.cache.get(key)
            if hit and hit[0] > time.monotonic():
                self.cache.move_to_end(key)
                emit(key, hit[1])
                return
            self.pending = (key, reader, emit, self.generation)
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        with self.lock:
            self.generation += 1
            self.selected = None
            self.pending = None

    def _run(self):
        while True:
            with self.lock:
                job = self.pending
                self.pending = None
                if not job:
                    self.running = False
                    return
            key, reader, emit, generation = job

            def current():
                with self.lock:
                    return self.generation == generation

            try:
                value = reader(current)
            except Exception:
                value = {'scope': 'Kwaliteit niet vermeld', 'labels': []}
            with self.lock:
                if self.generation != generation:
                    continue
                self.cache[key] = (time.monotonic() + (600 if value.get('labels') else 25), value)
                self.cache.move_to_end(key)
                if len(self.cache) > 192:
                    self.cache.popitem(last=False)
                if self.pending and self.pending[0] == key:
                    self.pending = None
                emit(key, value)
