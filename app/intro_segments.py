"""Read only intro markers returned by the currently authorized media source."""

from .core import quoteid


def integer(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 17:
        return int(value)
    return -1


def intro_segments(provider, client, item_id, version_id=''):
    plex = provider == 'plex'
    if plex:
        doc = client.browse('/library/metadata/' + quoteid(item_id), {'includeMarkers': '1'}, timeout=4)
        item = next(iter(doc.get('Metadata') or []), {})
        if item.get('type') != 'episode' or len(item.get('Media') or []) > 1:
            return []
        rows = item.get('Marker') or []
        fields = ('type', 'intro', 'startTimeOffset', 'endTimeOffset')
        scale = 1
    else:
        doc = client.json(
            '/MediaSegments/' + quoteid(version_id or item_id), {'includeSegmentTypes': 'Intro'}, timeout=4
        )
        rows = doc.get('Items') or []
        fields = ('Type', 'Intro', 'StartTicks', 'EndTicks')
        scale = 10_000

    kind, intro, start_key, end_key = fields
    valid = set()
    for row in rows[:64]:
        if not isinstance(row, dict) or row.get(kind) != intro:
            continue
        start, end = integer(row.get(start_key)), integer(row.get(end_key))
        # Round end upward for a fractional tick; never overshoot a whole medium.
        if 0 <= start < end <= 6 * 60 * 60 * 1000 * scale:
            a, b = start // scale, (end + scale - 1) // scale
            if b - a >= 250:
                valid.add((a, b))
    return [{'start': a, 'end': b} for a, b in sorted(valid)]
