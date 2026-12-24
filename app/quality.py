"""Choose an original, directly playable version for Nachtzaal.

Identity and video quality are separate: only a verified copy may compete.
No scoring rule invents HDR, assumes a larger file has a better encode, or
turns a non-playable version into a server transcode.
"""

import concurrent.futures
import re
import threading
import time
import urllib.error
from .i18n import UserMessage
from dataclasses import dataclass

from .catalog import stamp
from .core import quoteid
from .plex import safe

MAX_WIDTH = 4096
MAX_HEIGHT = 2160
METADATA_TIMEOUT = 5
OPTIONAL_BUDGET = 8
# Extra time for another server once the selected one has a playable original.
OPTIONAL_GRACE = 2.5
DIRECT_CODECS = frozenset(('hevc', 'av1', 'vp9', 'h264', 'mpeg4', 'mpeg2video', 'vc1', 'vp8'))
CODEC_ALIASES = {'h265': 'hevc', 'hvc1': 'hevc', 'avc': 'h264', 'avc1': 'h264', 'mpeg2': 'mpeg2video'}
PROVIDERS = frozenset(('imdb', 'tmdb', 'tvdb'))


def number(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def integer(value, *fallbacks):
    return next((num for v in (value,) + fallbacks if (num := number(v))), 0)


def truth(value):
    return str(value).strip().lower() in ('true', '1', 'yes')


def video_codec(value):
    codec = str(value or '').strip().lower()
    return CODEC_ALIASES.get(codec, codec)


def identities(values):
    keys = {}
    for raw in values:
        p, sep, i = str(raw).lower().partition('://')
        if sep and p in PROVIDERS and re.fullmatch(r'(?:tt)?[1-9][0-9]*|tt0[0-9]+', i) and len(i) < 24:
            keys.setdefault(p, set()).add(i)
    if any(len(ids) != 1 for ids in keys.values()):
        return {}
    return {p: next(iter(ids)) for p, ids in keys.items()}


def provider_ids(provider, item):
    if provider == 'plex':
        return identities(x.get('id', '') for x in item.get('Guid', []) or [] if isinstance(x, dict))
    return identities(
        f'{provider}://{value}' for provider, value in (item.get('ProviderIds') or {}).items() if value is not None
    )


def matches(a, b):
    shared = set(a).intersection(b)
    return bool(shared) and all(a[p] == b[p] for p in shared)


def conflicts(a, b):
    return any(a[p] != b[p] for p in set(a).intersection(b))


def norm_title(title):
    return ''.join(ch for ch in str(title or '').casefold() if ch.isalnum())


@dataclass(frozen=True)
class Identity:
    type: str
    ids: dict
    title: str
    season: object
    episode: object
    parent: str
    duration: int
    position: int
    edition: str
    viewed: int = 0  # epoch seconds of the last playback, 0 when unknown


def identity(provider, item):
    if provider == 'plex':
        ty = str(item.get('type') or '').lower()
        return Identity(
            ty,
            provider_ids(provider, item),
            str(item.get('title') or ''),
            item.get('parentIndex'),
            item.get('index'),
            str(item.get('grandparentRatingKey') or ''),
            number(item.get('duration')),
            number(item.get('viewOffset')),
            norm_title(item.get('editionTitle')),
            number(item.get('lastViewedAt')),
        )
    ty = str(item.get('Type') or '').lower()
    return Identity(
        ty,
        provider_ids(provider, item),
        str(item.get('Name') or ''),
        item.get('ParentIndexNumber'),
        item.get('IndexNumber'),
        str(item.get('SeriesId') or ''),
        number(item.get('RunTimeTicks')) // 10000,
        number((item.get('UserData') or {}).get('PlaybackPositionTicks')) // 10000,
        norm_title(item.get('EditionTitle')),
        stamp(re.sub(r'\.[0-9]+', '', str((item.get('UserData') or {}).get('LastPlayedDate') or ''))),
    )


def runtime_close(a, b):
    return bool(a and b and abs(a - b) <= max(12000, min(a, b) // 50))


def same_video(a, b, same_series=False):
    if a.type != b.type or a.type not in ('movie', 'episode') or conflicts(a.ids, b.ids):
        return False
    # Guard against playing a different cut or an episode ordered differently by a provider.
    if a.edition != b.edition and (a.edition or b.edition):
        return False
    if a.duration and b.duration and not runtime_close(a.duration, b.duration):
        return False
    if a.type == 'movie':
        return matches(a.ids, b.ids)
    if (a.season, a.episode) != (b.season, b.episode) or not a.episode or a.season is None:
        return False
    if matches(a.ids, b.ids):
        return True
    # Require parent ID and a non-generic matching episode label when episode IDs are missing.
    label = norm_title(a.title)
    return bool(
        same_series
        and label
        and label == norm_title(b.title)
        and not re.fullmatch(r'(episode|aflevering|folge|episodio|chapter|part|deel|e)[0-9]+', label)
    )


@dataclass(frozen=True)
class Video:
    width: int
    height: int
    codec: str
    depth: int
    bitrate: int
    hdr: str = ''
    dv_only: bool = False
    dolby_vision: bool = False
    dv_profile: int = 0

    def usable(self, *, native_dolby_vision=False):
        # Keep support for older servers that omit codec metadata. When the
        # server does name a codec, never select one outside the direct-play set.
        codec = video_codec(self.codec)
        return (
            # Native Hades can attempt the original Dolby Vision bitstream.
            # Keep the old base-layer requirement for Qt, software HDR preview
            # and the optional mpv route; never promote an unknown DV codec.
            (not self.dv_only or (native_dolby_vision and codec in ('hevc', 'av1')))
            and self.width <= MAX_WIDTH
            and self.height <= MAX_HEIGHT
            and (not codec or codec in DIRECT_CODECS)
        )

    def rank(self, *, native_dolby_vision=False):
        pixels = self.width * self.height
        # 3840x1600 and 1920x800 are wide 4K and 1080p respectively, not lower resolution tiers.
        res = (
            4
            if self.width >= 3600 or self.height >= 2000
            else (
                3
                if self.width >= 2500 or self.height >= 1350
                else 2
                if self.width >= 1800 or self.height >= 1000
                else (1 if pixels else 0)
            )
        )
        codec = video_codec(self.codec)
        # Native Hades understands dynamic metadata. Do not automatically
        # promote experimental P4 or unclassified DV-only sources over HDR10.
        hdr_rank = {'HDR10+': 3, 'HDR10': 3, 'HLG': 2}.get(self.hdr, 0)
        if native_dolby_vision:
            if (self.dolby_vision or self.dv_only) and (not self.dv_only or self.dv_profile in (5, 10)):
                hdr_rank = 5
            elif self.hdr == 'HDR10+':
                hdr_rank = 4
        # Bitrate is only a final tie-break for the same codec, not a way to compare codecs.
        return (res, int(codec in DIRECT_CODECS), hdr_rank, pixels, self.depth)

    def label(self, provider, *, native_dolby_vision=False):
        name = 'Plex' if provider == 'plex' else 'Jellyfin'
        if not (self.width and self.height):
            return name + ' · Origineel'
        size = '4K' if self.width >= 3600 or self.height >= 2000 else f'{self.height}p'
        hdr = 'Dolby Vision' if native_dolby_vision and (self.dolby_vision or self.dv_only) else self.hdr
        bits = [name, size, hdr]
        if self.depth:
            bits.append(f'{self.depth}-bit')
        if self.bitrate:
            bits.append(f'{self.bitrate / 1000000:.1f}'.replace('.', ',') + ' Mbit/s')
        return ' · '.join(x for x in bits if x)


def media_video(provider, media, streams):
    if provider == 'plex':
        s = next((r for r in streams if str(r.get('streamType')) == '1'), {})
        transfer = str(s.get('colorTrc') or '').casefold()
        dv = truth(s.get('DOVIPresent'))
        compat = number(s.get('DOVIBLCompatID', s.get('DOVIBLCompatId')))
        profile = integer(s.get('DOVIProfile'), s.get('DvProfile'))
        # Profiles 7 and HDR10-compatible 8.1 have an HDR10 fallback layer; profile 5 does not.
        hdr10_bl = dv and ((profile == 7 and truth(s.get('DOVIBLPresent'))) or (profile == 8 and compat == 1))
        hlg_bl = dv and profile == 8 and compat == 4
        dynamic_range = str(s.get('videoDynamicRange') or '').casefold()
        hdr10plus = truth(s.get('HDR10PlusPresent', s.get('hdr10PlusPresent'))) or dynamic_range in (
            'hdr10+',
            'hdr10plus',
        )
        hdr = (
            'HLG'
            if hlg_bl or transfer in ('arib-std-b67', 'hlg')
            else 'HDR10+'
            if hdr10plus
            else ('HDR10' if hdr10_bl or transfer == 'smpte2084' else '')
        )
        if not hdr and transfer in ('bt709', 'bt470m', 'bt470bg', 'smpte170m', 'gamma22', 'gamma28', 'srgb'):
            hdr = 'SDR'
        codec = str(s.get('codec') or media.get('videoCodec') or '').lower()
        depth = integer(s.get('bitDepth'), media.get('videoBitDepth'))
        resolution = {'4k': (3840, 2160), '2160': (3840, 2160), '1080': (1920, 1080), '720': (1280, 720)}
        size = resolution.get(str(media.get('videoResolution') or '').casefold(), (0, 0))
        return Video(
            integer(s.get('width'), media.get('width'), size[0]),
            integer(s.get('height'), media.get('height'), size[1]),
            codec,
            depth,
            1000 * integer(s.get('bitrate'), media.get('bitrate')),
            hdr,
            dv and not (hdr10_bl or hlg_bl),
            dv,
            profile,
        )
    s = next(
        (r for r in streams if r.get('Type') == 'Video' and not r.get('IsExternal') and not r.get('IsAttachedPic')), {}
    )
    vr = re.sub(r'[^a-z0-9]', '', str(s.get('VideoRangeType') or '').casefold())
    track = str(s.get('ColorTransfer') or '').casefold()
    dv = vr.startswith(('dovi', 'dolbyvision')) or truth(s.get('IsDolbyVision'))
    profile = integer(s.get('DvProfile'), s.get('DOVIProfile'), s.get('DolbyVisionProfile'))
    hdr10_bl = 'hdr10' in vr and dv
    hlg_bl = 'hlg' in vr and dv
    sdr_bl = vr.endswith('sdr') and dv
    hdr = (
        'HDR10+'
        if 'hdr10plus' in vr
        else 'HDR10'
        if 'hdr10' in vr or track == 'smpte2084'
        else 'HLG'
        if 'hlg' in vr or track == 'arib-std-b67'
        else 'SDR'
        if vr == 'sdr' or sdr_bl or track == 'bt709'
        else ''
    )
    width = integer(s.get('Width'), media.get('Width'))
    height = integer(s.get('Height'), media.get('Height'))
    return Video(
        width,
        height,
        str(s.get('Codec') or '').lower(),
        number(s.get('BitDepth')),
        integer(s.get('BitRate'), media.get('Bitrate')),
        hdr,
        dv and not (hdr10_bl or hlg_bl or sdr_bl),
        dv,
        profile,
    )


@dataclass(frozen=True)
class Choice:
    provider: str
    id: str
    item: Identity
    video: Video
    route: str
    streams: tuple
    session: str = ''
    version_id: str = ''


def choose(choices, prefer, *, preferred_source='auto', native_dolby_vision=False):
    options = [c for c in choices if c.video.usable(native_dolby_vision=native_dolby_vision)]
    if not options:
        if native_dolby_vision:
            raise UserMessage('De originele videobron kon niet worden geopend.')
        raise UserMessage('Geen rechtstreeks afspeelbare versie tot 4K gevonden. Probeer een SDR- of HDR10-versie.')
    # Opt-in provider priority applies only to verified, directly playable copies.
    # A missing or unsuitable preferred copy never hides the other provider.
    if preferred_source in ('plex', 'jellyfin'):
        options = [c for c in options if c.provider == preferred_source] or options
    best_rank = max(c.video.rank(native_dolby_vision=native_dolby_vision) for c in options)
    tied = [c for c in options if c.video.rank(native_dolby_vision=native_dolby_vision) == best_rank]
    best_by_codec = {}
    # Different codecs get independent lanes instead of treating equal bits as equal quality.
    for c in tied:
        key = video_codec(c.video.codec)
        old = best_by_codec.get(key)
        if old is None or (c.video.bitrate, c.provider == prefer) > (old.video.bitrate, old.provider == prefer):
            best_by_codec[key] = c
    return max(best_by_codec.values(), key=lambda c: c.provider == prefer)


def resume_position(selected, played):
    """Bookmark for the copy that will play, given the copy the user selected."""
    if not selected.position or not runtime_close(selected.duration, played.duration):
        return played.position
    # Each server keeps its own bookmark. The most recent one wins; without two
    # dates, use the bookmark the user saw on the selected title.
    if played.position and selected.viewed and played.viewed > selected.viewed:
        return played.position
    return min(selected.position, max(0, played.duration - 1000))


def _unreachable(error):
    return isinstance(error, OSError) and not isinstance(error, urllib.error.HTTPError)


def _background(fn, *args):
    # Daemon threads, unlike a pool, can be left behind without delaying playback or exit.
    future = concurrent.futures.Future()

    def run():
        try:
            future.set_result(fn(*args))
        except BaseException as error:
            future.set_exception(error)

    threading.Thread(target=run, daemon=True).start()
    return future


def _read(cat, rid):
    if cat.kind == 'plex':
        return cat.c.detail_native(rid, timeout=METADATA_TIMEOUT)
    return cat.c.detail(rid, timeout=METADATA_TIMEOUT)


def _candidates(cat, rid, item, ident):
    if cat.kind == 'plex':
        for m in item.get('Media', []) or []:
            parts = m.get('Part', []) or []
            if len(parts) != 1:
                # Direct play is one original resource, not just the first file of a multi-part movie.
                continue
            part = parts[0]
            key = safe(part.get('key'))
            if not key.startswith('/library/parts/'):
                continue
            streams = tuple(part.get('Stream', []) or [])
            yield Choice('plex', rid, ident, media_video('plex', m, streams), key, streams)
    else:
        session, sources = cat.c.playback_sources(rid, timeout=METADATA_TIMEOUT)
        for src in sources:
            if src.get('Protocol', 'File') not in ('File', 'Http') or src.get('SupportsDirectPlay') is False:
                continue
            try:
                version = quoteid(src.get('Id') or '')
            except ValueError:
                continue
            streams = tuple(src.get('MediaStreams', []) or [])
            yield Choice(
                'jellyfin',
                rid,
                ident,
                media_video('jellyfin', src, streams),
                '/Videos/' + rid + '/stream',
                streams,
                session,
                version,
            )


def _row_id(provider, row):
    prefix = 'p_' if provider == 'plex' else 'j_'
    id = str(row.get('id') or '')
    if not id.startswith(prefix):
        return ''
    try:
        return quoteid(id[len(prefix) :])
    except ValueError:
        return ''


def _other_episodes(cat, src, known_series, deadline):
    if not known_series or src.season is None or not src.episode:
        return []
    out = []
    # Only traverse the same verified series, and only its matching season.
    for sr in known_series[:2]:
        if time.monotonic() >= deadline:
            break
        seasons = cat.children(sr, timeout=min(METADATA_TIMEOUT, max(0.1, deadline - time.monotonic())), limit=80)
        for season in seasons[:100]:
            if season.get('type') != 'Season' or str(season.get('season')) != str(src.season):
                continue
            season_id = _row_id(cat.kind, season)
            if not season_id:
                continue
            if time.monotonic() >= deadline:
                return out
            for episode in cat.children(
                season_id, timeout=min(METADATA_TIMEOUT, max(0.1, deadline - time.monotonic())), limit=150
            ):
                rowid = _row_id(cat.kind, episode)
                if rowid and episode.get('type') == 'Episode' and str(episode.get('episode')) == str(src.episode):
                    out.append((rowid, sr))
                if len(out) >= 4:
                    return out
    return out


def resolve(
    catalogs,
    provider,
    rid,
    prefer,
    hints=(),
    *,
    original_only=False,
    preferred_source='auto',
    native_dolby_vision=False,
):
    primary = catalogs[provider]
    item = _read(primary, rid)
    current = identity(provider, item)
    if not current.title:
        raise UserMessage('De geselecteerde titel kon niet worden gecontroleerd.')
    if original_only:
        versions = list(_candidates(primary, rid, item, current))
        if len(versions) != 1:
            raise UserMessage(
                'Kies voor deze test een titel met precies één mediaversie. Er wordt niet automatisch een andere kopie afgespeeld.'
            )
        if not versions[0].video.usable(native_dolby_vision=native_dolby_vision):
            if native_dolby_vision:
                raise UserMessage('De originele videobron kon niet worden geopend.')
            raise UserMessage('Deze versie heeft geen ondersteunde SDR- of HDR10-basislaag.')
        return versions[0], current.title, current.position
    source_parent = {}
    if current.type == 'episode' and current.parent and len(catalogs) > 1:
        try:
            source_parent = provider_ids(provider, _read(primary, quoteid(current.parent)))
        except (ValueError, OSError):
            pass

    def from_catalog(kind, cat):
        # Isolate a failing optional server; preserve the selected provider's ordinary error above.
        options = []
        deadline = time.monotonic() + OPTIONAL_BUDGET
        if kind == provider:
            options.append((rid, item, current))
        lib = list(cat.snap.get('library', []))
        rows = lib + list(cat.snap.get('resume', []))
        ids = []
        for key in hints[:6]:
            val = _row_id(kind, {'id': key})
            if val:
                ids.append((val, ''))
        want = 'Movie' if current.type == 'movie' else 'Episode'
        for row in rows:
            if row.get('type') == want and matches(current.ids, identities(row.get('guids', []))):
                val = _row_id(kind, row)
                if val:
                    ids.append((val, ''))
        if kind != provider and source_parent and current.type == 'episode':
            shows = [
                _row_id(kind, row)
                for row in lib
                if row.get('type') == 'Series' and matches(source_parent, identities(row.get('guids', [])))
            ]
            try:
                ids += _other_episodes(cat, current, [v for v in dict.fromkeys(shows) if v], deadline)
            except (KeyError, ValueError, OSError) as error:
                if _unreachable(error):
                    ids = []
        found = {}
        found_parent = {}
        for val, pr in ids:
            if kind == provider and val == rid:
                continue
            if val not in found:
                found[val] = None
            if pr:
                found_parent[val] = pr
        for val in list(found)[:4]:
            if time.monotonic() >= deadline:
                break
            try:
                data = _read(cat, val)
                other = identity(kind, data)
                matched_parent = False
                # Trust fresh parent metadata, not just the stored listing, for title/episode equivalence.
                if val in found_parent and other.parent == found_parent[val]:
                    matched_parent = matches(source_parent, provider_ids(kind, _read(cat, quoteid(other.parent))))
                if same_video(current, other, matched_parent):
                    options.append((val, data, other))
            except (KeyError, ValueError, OSError) as error:
                if _unreachable(error):
                    break  # do not spend a timeout on every other copy
        result = []
        first_error = None
        for key, data, ident in options:
            if not (kind == provider and key == rid) and time.monotonic() >= deadline:
                break
            try:
                result.extend(_candidates(cat, key, data, ident))
            except (KeyError, ValueError, OSError) as exc:
                if kind == provider and key == rid:
                    first_error = exc
        return result, first_error

    # If an optional server is slow, do not make a local original wait indefinitely.
    pending = {k: _background(from_catalog, k, cat) for k, cat in catalogs.items()}
    playable = any(c.video.usable(native_dolby_vision=native_dolby_vision) for c in pending[provider].result()[0])
    for kind, future in pending.items():
        # An explicitly preferred server, or the only one left, gets its full budget.
        if kind != provider:
            concurrent.futures.wait([future], OPTIONAL_GRACE if playable and kind != preferred_source else None)
    infos = [f.result() for f in pending.values() if f.done()]
    choices = [c for result, _ in infos for c in result]
    if not choices:
        err = next((err for _, err in infos if err), None)
        if isinstance(err, urllib.error.HTTPError):
            raise err
        if err:
            raise UserMessage('De originele videobron kon niet worden geopend.')
    choice = choose(choices, prefer, preferred_source=preferred_source, native_dolby_vision=native_dolby_vision)
    # Progress is written only against the actual selected source by the player. A bookmark
    # may move across copies only when duration has been checked and the actual copy is fresh.
    same = choice.provider == provider and choice.id == rid
    return choice, current.title, current.position if same else resume_position(current, choice.item)
