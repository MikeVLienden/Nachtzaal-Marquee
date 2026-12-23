"""Read one season and, when needed, its series without browsing children."""

from .core import quoteid, UserMessage, artwork_asset_path
from .network_files import NETWORK
from .quality_preview import TIMEOUT, detail_facts


def empty_details():
    return dict(seriesTitle='', seasonTitle='', overview='', poster='', backdrop='', cast=[])


def read_season(src, cat, has_artwork, rid, current):
    """Return safe artwork descriptors only; the GUI thread owns relay state."""
    result = empty_details()
    if not cat or not current():
        return result
    rid = quoteid(rid)
    if src in NETWORK:
        row = cat.row(rid)
        if row.get('type') == 'Season':
            result.update(
                seriesTitle=row.get('seriesTitle') or '',
                seasonTitle=row.get('title') or '',
                overview=row.get('overview') or '',
            )
            if has_artwork:
                for key in ('poster', 'backdrop'):
                    result[key] = ('url', key, rid, '')
        return result

    plex = src == 'plex'
    fetch = cat.c.detail_native if plex else cat.c.detail

    def read(key, expected):
        item = fetch(quoteid(key), timeout=TIMEOUT)
        kind = item.get('type' if plex else 'Type')
        actual = item.get('ratingKey' if plex else 'Id')
        if kind != expected or str(actual) != str(key):
            return {}
        return item

    season = read(rid, 'season' if plex else 'Season')
    if not season or not current():
        return result
    parent = season.get('parentRatingKey' if plex else 'SeriesId')
    try:
        parent = quoteid(parent) if parent else ''
    except UserMessage:
        parent = ''
    title = 'title' if plex else 'Name'
    summary = 'summary' if plex else 'Overview'

    def overview(item):
        value = item.get(summary)
        return value.strip() if isinstance(value, str) else ''

    result.update(
        seriesTitle=season.get('parentTitle' if plex else 'SeriesName') or '',
        seasonTitle=season.get(title) or '',
        overview=overview(season),
    )

    def fill(item, key):
        if not result['cast']:
            result['cast'] = detail_facts(src, item)['cast']
        if not has_artwork:
            return
        if plex:
            for field, paths in [('poster', ('thumb', 'parentThumb')), ('backdrop', ('art', 'parentArt'))]:
                for path in paths:
                    if not result[field] and artwork_asset_path(item.get(path)):
                        result[field] = ('asset', item[path])
        else:
            primary = (item.get('ImageTags') or {}).get('Primary')
            tags = item.get('BackdropImageTags') or []
            if not result['poster'] and primary:
                result['poster'] = ('url', 'poster', key, primary)
            if not result['backdrop'] and isinstance(tags, list) and tags:
                result['backdrop'] = ('url', 'backdrop', key, tags[0])

    fill(season, rid)
    if has_artwork and not plex:
        if not result['poster'] and parent and season.get('SeriesPrimaryImageTag'):
            result['poster'] = ('url', 'poster', parent, season['SeriesPrimaryImageTag'])
        tags = season.get('ParentBackdropImageTags')
        if not result['backdrop'] and isinstance(tags, list) and tags and parent == season.get('ParentBackdropItemId'):
            result['backdrop'] = ('url', 'backdrop', parent, tags[0])

    missing_art = has_artwork and not (result['poster'] and result['backdrop'])
    if (
        parent
        and str(parent) != rid
        and (missing_art or not result['seriesTitle'] or not result['cast'] or not result['overview'])
        and current()
    ):
        try:
            series = read(parent, 'show' if plex else 'Series')
            if series and current():
                result['seriesTitle'] = result['seriesTitle'] or series.get(title) or ''
                if not result['overview']:
                    result['overview'] = overview(series)
                fill(series, str(parent))
        except Exception:
            # Optional series metadata must never discard a successful season read.
            pass
    return result


def present_season(src, relay, details):
    """Register only accepted, current metadata with the GUI-owned relay."""
    result = dict(details) if 'seasonTitle' in details else empty_details()
    for field in ('poster', 'backdrop'):
        descriptor = result[field]
        if relay and descriptor:
            result[field] = relay.asset(descriptor[1]) if descriptor[0] == 'asset' else relay.url(*descriptor[1:])
        else:
            result[field] = ''
    if src == 'plex':
        result['cast'] = [
            dict(
                actor,
                rawPhoto=actor['photo'],
                photo=relay.asset(actor['photo'], 'cast') if relay and actor['photo'] else '',
            )
            for actor in result['cast']
        ]
    return result
