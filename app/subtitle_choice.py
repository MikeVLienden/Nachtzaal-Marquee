import html
import re
from .i18n import UserMessage

TEXT_SUBS = {'srt', 'subrip', 'ass', 'ssa', 'webvtt', 'vtt', 'mov_text', 'tx3g', 'text', 'ttml'}


def plex_text_sidecar(row):
    path = row.get('key')
    if not isinstance(path, str) or not re.fullmatch(r'/library/streams/[0-9]+(?:\.(?:vtt|srt|ass|ssa))?', path):
        return ''
    return path if str(row.get('codec', '')).lower() in {'srt', 'subrip', 'ass', 'ssa', 'webvtt', 'vtt'} else ''


def choices(streams):
    result = []
    for row in streams if isinstance(streams, list) else []:
        if not isinstance(row, dict) or str(row.get('streamType')) != '3':
            continue
        key = str(row.get('id', ''))
        codec = str(row.get('codec', '')).lower()
        if not key.isdecimal() or len(key) > 24:
            continue
        extended = row.get('extendedDisplayTitle')
        title = extended or row.get('displayTitle') or row.get('language') or 'Ondertitelspoor'
        if not extended and codec:
            title = f'{title} ({codec.upper()})'
        result.append(
            dict(
                key=key,
                label=' '.join(str(title).split())[:110],
                software=bool(plex_text_sidecar(row) or (codec in TEXT_SUBS and type(row.get('index')) is int)),
                selected=row.get('selected') in (True, 1, '1', 'true'),
            )
        )
        if len(result) >= 192:
            break
    return result


def selection(streams, key, sidecar_paths, software=False):
    if key == 'off':
        return {'kind': 'off', 'ix': -1}
    subs = [r for r in streams if str(r.get('streamType')) == '3']
    s = next((r for r in subs if str(r.get('id')) == key), None)
    if s is None:
        raise UserMessage('Het gekozen ondertitelspoor staat niet meer in deze versie.')
    path = plex_text_sidecar(s)
    if path and path in sidecar_paths:
        return {'kind': 'external', 'ix': sidecar_paths.index(path)}
    if s.get('key') and not path:
        raise UserMessage('Dit externe ondertitelbestand wordt niet ondersteund.')
    index = s.get('index', -1)
    if software and (str(s.get('codec', '')).lower() not in TEXT_SUBS or type(index) is not int or index < 0):
        raise UserMessage('Dit ondertitelspoor wordt niet ondersteund door de testspeler.')
    embedded = sorted(
        [r for r in subs if not r.get('key')],
        key=lambda r: r.get('index', 2147483647) if type(r.get('index')) is int else 2147483647,
    )
    if s not in embedded:
        raise UserMessage('Ondertitelspoor niet beschikbaar.')
    return {'kind': 'internal', 'ix': embedded.index(s), 'stream': index}


def caption(frame):
    text = getattr(frame, 'dialogue', None) or getattr(frame, 'text', None) or b''
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'replace')
    if not isinstance(text, str):
        return ''
    text = re.sub(r'\{[^}]{0,256}\}', '', text[:2000]).replace('\\N', '\n').replace('\\n', '\n')
    return html.escape(text.strip(), quote=False).replace('\n', '<br>')
