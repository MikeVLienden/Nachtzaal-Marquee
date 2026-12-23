"""Opt-in, allowlisted beta telemetry for the local system journal only."""

import json
import os
import sys
import threading
import time

# Cannot carry arbitrary text. Add new event values to this schema deliberately.
_EVENTS = {
    'app.start': ({'mode'}, (), 1),
    'app.stop': (set(), (), 1),
    'ui.browse': ({'section'}, ('section',), 3),
    'ui.results': ({'section', 'rows'}, ('section',), 4),
    'ui.preference': ({'setting'}, ('setting',), 5),
    'account.state': ({'provider', 'state'}, ('provider', 'state'), 3),
    'playback.request': ({'provider', 'mode'}, ('provider',), 2),
    'playback.resolved': ({'provider', 'mode', 'codec', 'range', 'width', 'height', 'cadence', 'ms'}, ('provider',), 2),
    'playback.state': ({'state'}, ('state',), 2),
    'playback.report': ({'provider', 'state'}, ('provider', 'state'), 30),
    'player.command': ({'mode', 'action'}, ('action',), 3),
    'player.connection': ({'mode', 'state'}, ('state',), 4),
    'player.state': ({'mode', 'state', 'status'}, ('state', 'status'), 3),
    'provider.request': ({'provider', 'operation', 'result', 'http', 'ms'}, ('provider', 'operation', 'result'), 15),
    'app.failure': ({'provider', 'operation', 'result', 'http'}, ('provider', 'operation', 'result'), 12),
}
_ENUMS = {
    'provider': frozenset({'plex', 'jellyfin', 'plex-cloud', 'smb', 'nfs', 'omdb'}),
    'mode': frozenset({'hades', 'film-os', 'qt', 'software', 'hdr-preview'}),
    'section': frozenset({'home', 'films', 'series', 'search', 'children', 'settings'}),
    'state': frozenset(
        {
            'playing',
            'paused',
            'stopped',
            'connected',
            'disconnected',
            'linked',
            'unlinked',
            'failed',
            'connecting',
            'started',
            'progress',
            'active',
            'inactive',
        }
    ),
    'status': frozenset({'none', 'loading', 'ready', 'buffering', 'ended', 'idle', 'invalid', 'error'}),
    'setting': frozenset(
        {
            'interfaceLanguage',
            'language',
            'playbackSource',
            'subtitle',
            'hadesSubtitlesEnabled',
            'hadesSubtitleLanguage',
            'seek',
            'seekStep',
            'resume',
            'matchRefresh',
        }
    ),
    'action': frozenset({'open', 'play', 'pause', 'stop', 'seek', 'audio', 'subtitle'}),
    'codec': frozenset({'h264', 'hevc', 'h265', 'av1', 'vp9', 'vp8', 'vc1', 'mpeg2video', 'mpeg4'}),
    'range': frozenset({'SDR', 'HDR10', 'HDR10+', 'HDR (PQ)', 'HLG', 'Dolby Vision'}),
    'cadence': frozenset({'unknown', 'variable', '23.976', '24', '25', '29.97', '30', '50', '59.94', '60', '120'}),
    'operation': frozenset(
        {
            'account',
            'artwork',
            'browse',
            'catalogue-initial',
            'catalogue-refresh',
            'controllers',
            'intro',
            'library',
            'metadata',
            'login',
            'logout-cache',
            'logout-session',
            'other',
            'pair',
            'play',
            'plexChoice',
            'preferences',
            'progress',
            'search',
            'search-episodes',
            'stream',
            'subs',
            'watch',
        }
    ),
    'result': frozenset({'ok', 'http', 'tls', 'dns', 'timeout', 'network', 'local', 'response', 'internal', 'user'}),
}
_NUMBERS = {
    'http': (100, 599),
    'ms': (0, 3600000),
    'rows': (0, 1000000),
    'width': (1, 8192),
    'height': (1, 8192),
}
_WINDOW = 60
_MAX_LINES = 60
_MAX_REQUESTS = 42  # Reserve room for playback/application state during request storms.
_MAX_KEYS = 256
_lock = threading.Lock()
_window = None
_count = 0
_requests = 0
_last = {}
_suppressed = {}


def enabled():
    return os.environ.get('NACHTZAAL_BETA_LOGGING') == '1'


def emit(event, **fields):
    """Emit only validated small events, at most 60 lines per 60-second bucket."""
    global _window, _count, _requests
    if not enabled() or type(event) is not str or event not in _EVENTS:
        return False
    allowed, dimensions, interval = _EVENTS[event]
    safe = {}
    for key in allowed:
        value = fields.get(key)
        if key in _NUMBERS:
            low, high = _NUMBERS[key]
            if type(value) is int and low <= value <= high:
                safe[key] = value
        elif type(value) is str and value in _ENUMS[key]:
            safe[key] = value
    identity = (event, *(safe.get(field) for field in dimensions))
    with _lock:
        now = time.monotonic()
        window = int(now // _WINDOW)
        if _window != window:
            _window, _count, _requests = window, 0, 0
            for key in [key for key, stamped in _last.items() if now - stamped >= 2 * _WINDOW]:
                _last.pop(key)
            # Even an identity that has never been admitted can be sampled out.
            for key in [key for key, (_, stamped) in _suppressed.items() if now - stamped >= 2 * _WINDOW]:
                _suppressed.pop(key)
        is_request = event == 'provider.request'
        if (
            _count >= _MAX_LINES
            or (is_request and _requests >= _MAX_REQUESTS)
            or now - _last.get(identity, float('-inf')) < interval
        ):
            # Move hits to the end and evict the least recently recorded count.
            count, _ = _suppressed.pop(identity, (0, now))
            if len(_suppressed) >= _MAX_KEYS:
                _suppressed.pop(next(iter(_suppressed)))
            _suppressed[identity] = (min(1000000, count + 1), now)
            return False
        if identity not in _last and len(_last) >= _MAX_KEYS:
            oldest = next(iter(_last))
            _last.pop(oldest)
            _suppressed.pop(oldest, None)
        _last[identity] = now
        _count += 1
        _requests += int(is_request)
        skipped, _ = _suppressed.pop(identity, (0, now))
        if skipped:
            safe['suppressed'] = skipped
        payload = {'v': 1, 'event': event, **safe}
        try:
            sys.stderr.write(
                'MarqueeBeta ' + json.dumps(payload, ensure_ascii=True, separators=(',', ':'), sort_keys=True) + '\n'
            )
            sys.stderr.flush()
        except (AttributeError, OSError, ValueError):
            return False
    return True


def request_operation(path):
    # Derive a bounded label from the route shape. Never serialize the route.
    if type(path) is not str:
        return 'other'
    route = path.casefold()
    if route.startswith(('/users/authenticate', '/quickconnect/', '/api/v2/', '/sessions/logout')):
        return 'account'
    if route.startswith(('/:/timeline', '/sessions/playing')):
        return 'progress'
    if '/images/' in route or route.startswith('/photo/') or '/thumb/' in route or '/art/' in route:
        return 'artwork'
    if '/subtitles/' in route:
        return 'subs'
    if route.startswith('/library/parts/') or (route.startswith('/videos/') and route.endswith('/stream')):
        return 'stream'
    if route.endswith('/playbackinfo'):
        return 'play'
    if route.startswith('/search'):
        return 'search'
    if route.startswith(('/items', '/library/', '/users/')):
        return 'library'
    return 'other'


def open_request(open_call, request, *, timeout, provider, path):
    if not enabled():
        return open_call(request, timeout=timeout)
    started = time.monotonic()
    operation = request_operation(path)
    try:
        response = open_call(request, timeout=timeout)
    except Exception as error:
        from .diagnostics import failure_category

        result, status = failure_category(error)
        emit(
            'provider.request',
            provider=provider,
            operation=operation,
            result=result,
            http=status,
            ms=round((time.monotonic() - started) * 1000),
        )
        raise
    emit(
        'provider.request',
        provider=provider,
        operation=operation,
        result='ok',
        http=getattr(response, 'status', None),
        ms=round((time.monotonic() - started) * 1000),
    )
    return response


def cadence_label(rate):
    if type(rate) not in (int, float):
        return 'unknown'
    if rate == -1:
        return 'variable'
    if not 0 < rate <= 240:
        return 'unknown'
    return f'{rate:.3f}'.rstrip('0').rstrip('.')
