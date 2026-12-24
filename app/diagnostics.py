"""Classify failures and log stack coordinates without recording private data."""

import errno
import json
import re
import socket
import ssl
import sys
import traceback
import urllib.error
from pathlib import Path

_APP_DIR = str(Path(__file__).resolve().parent)
_NETWORK_ERRNOS = frozenset(
    getattr(errno, name)
    for name in (
        'ECONNABORTED',
        'ECONNREFUSED',
        'ECONNRESET',
        'EHOSTDOWN',
        'EHOSTUNREACH',
        'ENETDOWN',
        'ENETRESET',
        'ENETUNREACH',
        'ENOTCONN',
        'EPIPE',
        'ETIMEDOUT',
    )
    if hasattr(errno, name)
)
_OPERATIONS = frozenset(
    {
        'browse',
        'catalogue-initial',
        'catalogue-refresh',
        'controllers',
        'intro',
        'login',
        'logout-cache',
        'logout-session',
        'pair',
        'play',
        'plexChoice',
        'progress',
        'search-episodes',
        'subs',
        'watch',
    }
)
_PROVIDERS = frozenset({'plex', 'jellyfin', 'smb', 'nfs', 'omdb'})
_SAFE_TYPES = (
    (urllib.error.HTTPError, 'HTTPError'),
    (urllib.error.URLError, 'URLError'),
    (ssl.SSLError, 'SSLError'),
    (socket.gaierror, 'gaierror'),
    (TimeoutError, 'TimeoutError'),
    (ConnectionError, 'ConnectionError'),
    (json.JSONDecodeError, 'JSONDecodeError'),
    (KeyError, 'KeyError'),
    (TypeError, 'TypeError'),
    (AttributeError, 'AttributeError'),
    (ValueError, 'ValueError'),
    (OSError, 'OSError'),
    (RuntimeError, 'RuntimeError'),
)


def failure_category(error):
    """Return a stable category and, only for HTTP, a safe numeric status."""
    if isinstance(error, urllib.error.HTTPError):
        code = error.code
        return 'http', code if type(code) is int and 100 <= code <= 599 else None
    cause = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(cause, ssl.SSLError):
        return 'tls', None
    if isinstance(cause, socket.gaierror):
        return 'dns', None
    if isinstance(cause, TimeoutError) or (isinstance(cause, OSError) and cause.errno == errno.ETIMEDOUT):
        return 'timeout', None
    if (
        isinstance(error, urllib.error.URLError)
        or isinstance(cause, ConnectionError)
        or (isinstance(cause, OSError) and type(cause.errno) is int and cause.errno in _NETWORK_ERRNOS)
    ):
        return 'network', None
    if isinstance(error, json.JSONDecodeError):
        return 'response', None
    if isinstance(error, OSError):
        return 'local', None
    return 'internal', None


def _app_stack(tb):
    # Use code metadata only, never locals, exception text, URLs, repr or source
    # snippets. Discard frames outside this trusted app directory.
    stack = []
    for frame, lineno in traceback.walk_tb(tb):
        code = frame.f_code
        path = Path(code.co_filename)
        name = code.co_name
        if str(path.parent) != _APP_DIR:
            continue
        if re.fullmatch(r'[A-Za-z0-9_]+\.py', path.name) and re.fullmatch(r'(?:[A-Za-z0-9_]+|<[a-z]+>)', name):
            stack.append(f'{path.name}:{lineno}:{name}')
    return ' > '.join(stack[-12:]) or '-'


def log_failure(operation, error, *, provider=None, category=None):
    """Write an allowlisted one-line traceback to stderr (systemd journal)."""
    declared, status = failure_category(error)
    kind = category if category == 'user' else declared
    operation = operation if operation in _OPERATIONS else 'operation'
    provider = provider if provider in _PROVIDERS else '-'
    error_type = next((name for cls, name in _SAFE_TYPES if isinstance(error, cls)), 'Exception')
    from . import beta_log

    # Structured telemetry is additive. Its rate budget must not hide an
    # existing sanitized traceback with a different call site.
    beta_log.emit('app.failure', provider=provider, operation=operation, result=kind, http=status)
    status_part = f' http={status}' if status is not None else ''
    try:
        sink = sys.stderr
        sink.write(
            f'MarqueeError operation={operation} provider={provider} category={kind} '
            f'type={error_type}{status_part} traceback={_app_stack(error.__traceback__)}\n'
        )
        sink.flush()
    except (AttributeError, OSError, ValueError):
        # Diagnostic output can be closed or unavailable in GUI contexts.
        pass
