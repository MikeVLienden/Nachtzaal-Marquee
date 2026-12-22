"""Find the next available regular episode in the selected server's own series."""

from .core import quoteid


def number(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 9:
        return int(value)
    return 0


def next_episode(catalog, episode_id):
    """Use server IDs, never a title search or a mixed 'continue watching' shelf."""
    episode_id = quoteid(episode_id)
    plex = catalog.kind == 'plex'
    prefix = {'plex': 'p_', 'jellyfin': 'j_', 'smb': 's_', 'nfs': 'n_'}[catalog.kind]
    read = catalog.c.detail_native if plex else catalog.c.detail
    item = read(episode_id, timeout=4)
    if (item.get('type') if plex else item.get('Type')) != ('episode' if plex else 'Episode'):
        return {}
    season = number(item.get('parentIndex' if plex else 'ParentIndexNumber'))
    start = number(item.get('index' if plex else 'IndexNumber'))
    end = max(start, number(item.get('IndexNumberEnd')) if not plex else 0)
    # Season-zero specials have no dependable position in the main sequence.
    if season <= 0 or start <= 0:
        return {}
    season_id = item.get('parentRatingKey' if plex else 'SeasonId') or item.get('ParentId')
    series_id = item.get('grandparentRatingKey' if plex else 'SeriesId')

    def children(native_id):
        return catalog.children(quoteid(native_id), timeout=4, limit=500)

    def first_after(rows, expected_season, after):
        # Do not silently choose another edition if the exact episode number is ambiguous.
        ranked = {}
        for row in rows:
            ep = number(row.get('episode'))
            if (
                row.get('type') == 'Episode'
                and row.get('available', True)
                and row.get('id', '').startswith(prefix)
                and row['id'] != prefix + episode_id
                and number(row.get('season')) == expected_season
                and ep > after
            ):
                ranked.setdefault(ep, {})[row['id']] = row
        if not ranked:
            return {}
        first = ranked[min(ranked)]
        return next(iter(first.values())) if len(first) == 1 else None

    if not season_id:
        return {}
    match = first_after(children(season_id), season, end)
    if match is None or match or not series_id:
        return match or {}

    # Look across regular seasons, in numbered order. Cap work if the server lists
    # many upcoming/empty seasons. Never open a different show or a virtual placeholder.
    future = {}
    for row in children(series_id):
        n = number(row.get('season'))
        id = row.get('id', '')
        if row.get('type') == 'Season' and n > season and id.startswith(prefix):
            future.setdefault(n, set()).add(id[len(prefix) :])
    for n in sorted(future)[:3]:
        if len(future[n]) != 1:
            return {}
        match = first_after(children(next(iter(future[n]))), n, 0)
        if match is None or match:
            return match or {}
    return {}


def season_episodes(catalog, episode_id):
    """Use the selected source's season endpoint, including season-zero specials."""
    episode_id = quoteid(episode_id)
    plex = catalog.kind == 'plex'
    prefix = {'plex': 'p_', 'jellyfin': 'j_', 'smb': 's_', 'nfs': 'n_'}[catalog.kind]
    read = catalog.c.detail_native if plex else catalog.c.detail
    item = read(episode_id, timeout=4)
    if (item.get('type') if plex else item.get('Type')) != ('episode' if plex else 'Episode'):
        return []
    raw_season = item.get('parentIndex' if plex else 'ParentIndexNumber')
    if type(raw_season) is not int and not (
        isinstance(raw_season, str) and raw_season.isascii() and raw_season.isdecimal()
    ):
        return []
    season = number(raw_season)
    season_id = item.get('parentRatingKey' if plex else 'SeasonId') or item.get('ParentId')
    if season < 0 or not season_id:
        return []
    rows = catalog.children(quoteid(season_id), timeout=4, limit=500)
    found = {}
    for row in rows:
        ident = row.get('id', '')
        if (
            row.get('type') != 'Episode'
            or not row.get('available', True)
            or not isinstance(ident, str)
            or not ident.startswith(prefix)
            or row.get('season') is None
            or number(row.get('season')) != season
        ):
            continue
        try:
            quoteid(ident[2:])
        except ValueError:
            continue
        found.setdefault(ident, row)
    # A missing current row means the server did not return this actual season.
    if prefix + episode_id not in found:
        return []
    return sorted(found.values(), key=lambda row: (number(row.get('episode')), row['id']))
