"""Pinned Tribu native OIDC API reconciliation; credentials enter through stdin."""
from dataclasses import dataclass, field
import json
import subprocess
from urllib.parse import urlsplit

import homelab as h

TRANSPORT = r'''
import json, socket, sys, urllib.parse, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args): return None
try:
    value = json.load(sys.stdin)
    assert (value['method'], value['path']) in (('GET', '/admin/oidc'), ('PUT', '/admin/oidc'), ('POST', '/admin/oidc/test'))
    if value['path'] == '/admin/oidc/test':
        host = urllib.parse.urlsplit(value['data']['issuer']).hostname
        assert socket.gethostbyname(host) == socket.gethostbyname('traefik')
    body = json.dumps(value['data']).encode() if value['data'] is not None else None
    request = urllib.request.Request('http://127.0.0.1:8000' + value['path'], data=body,
        method=value['method'], headers={'Authorization': 'Bearer ' + value['token'], 'Content-Type': 'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
        data = response.read(1048577)
        assert len(data) <= 1048576
        json.loads(data)
        sys.stdout.write(data.decode())
except Exception:
    sys.exit(1)
'''


class API:
    def __init__(self, c, token):
        h.require(isinstance(token, str) and token and not any(x.isspace() for x in token),
                  'Enter a native Tribu instance-admin token with admin:read and admin:write scopes')
        self.c, self.token = c, token

    def request(self, method, path, data=None):
        try:
            raw = h.compose(self.c, 'family', 'exec', '-T', 'backend', 'python', '-c', TRANSPORT,
                            capture=True, stdin_text=json.dumps({'method': method, 'path': path, 'data': data, 'token': self.token}))
            result = json.loads(raw)
            h.require(isinstance(result, dict), 'Unsupported Tribu response')
            return result
        except (ValueError, subprocess.CalledProcessError):
            raise h.SafetyError('Tribu admin API failed; check native token/scopes, local DNS and service readiness') from None


@dataclass
class Plan:
    before: dict = field(repr=False)
    desired: dict = field(repr=False)
    changes: list


def plan(api, domain, client):
    before = api.request('GET', '/admin/oidc')
    desired = {'enabled': True, 'preset': 'authentik', 'button_label': 'Sign in with Authentik',
               'issuer': f'https://auth.{domain}/application/o/family/',
               'client_id': client['clientId'], 'scopes': 'openid profile email',
               'allow_signup': True, 'disable_password_login': False}
    h.require(set(desired) | {'client_secret_set', 'ready', 'effective_callback_url'} <= set(before),
              'Unsupported Tribu OIDC schema')
    h.require(before['effective_callback_url'] == f'https://family.{domain}/auth/oidc/callback',
              'Tribu base URL conflicts with the exact HTTPS callback')
    configured = before.get('issuer') or before.get('client_id') or before.get('client_secret_set') or before.get('enabled')
    h.require(not configured or all(before.get(k) == v for k, v in desired.items()),
              'Existing Tribu OIDC settings conflict; no automatic replacement')
    changes = [k for k, v in desired.items() if before.get(k) != v]
    if not before['client_secret_set']: changes.append('client_secret')
    return Plan(before, desired, changes)


def discovery(api, domain):
    issuer = f'https://auth.{domain}/application/o/family/'
    result = api.request('POST', '/admin/oidc/test', {'issuer': issuer})
    h.require(result.get('ok') is True and result.get('issuer') == issuer,
              'Tribu could not verify local Authentik discovery')
    for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri'):
        url = urlsplit(result.get(key, ''))
        h.require(url.scheme == 'https' and url.netloc == 'auth.' + domain,
                  'Unexpected Tribu OIDC discovery endpoint')


def apply(api, domain, client, reviewed):
    h.require(plan(api, domain, client) == reviewed, 'Tribu settings changed after review')
    discovery(api, domain)
    if reviewed.changes:
        body = dict(reviewed.desired)
        if not reviewed.before['client_secret_set']: body['client_secret'] = client['clientSecret']
        api.request('PUT', '/admin/oidc', body)
    after = plan(api, domain, client)
    h.require(not after.changes and after.before.get('ready') is True, 'Tribu OIDC readback incomplete')
