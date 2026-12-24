"""Interactive Jellyfin Quick Connect and Plex link via explicit, expiring codes."""

import json, time, urllib.request as rq, urllib.parse as ur
from .core import Client, RejectRedirect
from .i18n import UserMessage
from .version import APP_NAME, APP_VERSION, DEVICE_NAME
from . import beta_log

PLEX_CONNECTION_ERRORS = {
    'denied': 'De Plex-server weigert toegang. Controleer of dit account toegang heeft tot de bibliotheek.',
    'tls': 'De beveiligde Plex-verbinding kon niet worden gecontroleerd. Controleer datum, tijd en het servercertificaat.',
    'http': 'De Plex-server gaf geen geldig bibliotheekantwoord. Controleer het serveradres en probeer opnieuw.',
    'dns': 'De naam van de Plex-server is niet bereikbaar via DNS. Controleer de DNS-instellingen van dit apparaat.',
    'network': 'De Plex-server is niet bereikbaar vanaf dit apparaat. Controleer het netwerk en probeer opnieuw.',
}


def quick(client, oncode, still):
    r = client.json('/QuickConnect/Initiate', method='POST', data={})
    secret = r['Secret']
    oncode(r['Code'])
    for _ in range(90):
        if not still():
            raise UserMessage('Koppelen geannuleerd.')
        time.sleep(2)
        d = client.json('/QuickConnect/Connect', {'secret': secret})
        if d.get('Authenticated'):
            v = client.json('/Users/AuthenticateWithQuickConnect', data={'Secret': secret})
            client.uid = v['User']['Id']
            client.token = v['AccessToken']
            return dict(
                server=client.base, uid=client.uid, token=client.token, name=v['User']['Name'], device=client.device
            )
    raise UserMessage('Deze code is verlopen.')


def cloud(path, device, method='GET', token=None, params=None):
    if not path.startswith('/api/v2/'):
        raise ValueError('Ongeldig Plex-pad.')
    h = {
        'Accept': 'application/json',
        'X-Plex-Product': APP_NAME,
        'X-Plex-Client-Identifier': device,
        'X-Plex-Version': APP_VERSION,
        'X-Plex-Platform': 'Linux',
        'X-Plex-Device': DEVICE_NAME,
    }
    if token:
        h['X-Plex-Token'] = token
    url = 'https://plex.tv' + path + ('?' + ur.urlencode(params) if params else '')
    op = rq.build_opener(RejectRedirect())
    req = rq.Request(url, method=method, headers=h, data=b'' if method == 'POST' else None)
    with beta_log.open_request(op.open, req, timeout=12, provider='plex-cloud', path=path) as res:
        return json.loads(res.read(1_000_000))


def plex_pin(device, oncode, still):
    pin = cloud('/api/v2/pins', device, 'POST', params={'strong': 'false'})
    oncode(pin['code'])
    for _ in range(min(150, int(pin.get('expiresIn', 300)) // 2)):
        if not still():
            raise UserMessage('Koppelen geannuleerd.')
        time.sleep(2)
        r = cloud('/api/v2/pins/' + str(int(pin['id'])), device)
        if r.get('authToken'):
            d = cloud(
                '/api/v2/resources', device, token=r['authToken'], params={'includeHttps': '1', 'includeRelay': '0'}
            )
            servers = []
            for item in d:
                if 'server' not in item.get('provides', '') or not item.get('accessToken'):
                    continue
                choices = [
                    x
                    for x in item.get('connections', [])
                    if not x.get('relay') and x.get('uri', '').startswith('https://')
                ]
                choices.sort(key=lambda x: not x.get('local'))
                if choices:
                    servers.append(
                        (item.get('name', 'Plex Media Server'), [x['uri'] for x in choices], item['accessToken'])
                    )
            if not servers:
                raise UserMessage(
                    'Geen eigen of gedeelde Plex-server via HTTPS gevonden. Configureer eventueel handmatig een LAN-server.'
                )
            return servers
    raise UserMessage('De Plex-code is verlopen.')


def connect_plex_server(addresses, token, device, still):
    """Probe only the advertised HTTPS endpoints; never downgrade TLS."""
    import socket, ssl, urllib.error
    from .plex import Plex

    reasons = set()
    for url in list(dict.fromkeys(addresses))[:4]:
        if not still():
            break
        try:
            if ur.urlsplit(url).scheme != 'https':
                continue
            c = Plex(url, 'plex', token, device)
            c.libraries(timeout=3)
            return c
        except urllib.error.HTTPError as e:
            reasons.add('access' if e.code in (401, 403) else 'http')
        except OSError as e:
            reason = getattr(e, 'reason', e)
            reasons.add(
                'tls'
                if isinstance(reason, ssl.SSLError)
                else 'dns'
                if isinstance(reason, socket.gaierror)
                else 'network'
            )
        except (ValueError, TypeError):
            reasons.add('http')
    for reason, status in (('access', 'denied'), ('tls', 'tls'), ('http', 'http'), ('dns', 'dns')):
        if reason in reasons:
            raise UserMessage(PLEX_CONNECTION_ERRORS[status])
    raise UserMessage(PLEX_CONNECTION_ERRORS['network'])
