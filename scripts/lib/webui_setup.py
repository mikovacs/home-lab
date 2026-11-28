"""Persistent native OIDC through Open WebUI's supported administrator API."""
from dataclasses import dataclass, field
import json
import subprocess

import homelab as h

TRANSPORT = r'''
import json, sys, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args): return None
try:
    value = json.load(sys.stdin)
    assert value['path'] in ('/admin/config', '/admin/config/oauth')
    assert value['method'] in ('GET', 'POST')
    body = json.dumps(value['data']).encode() if value['data'] is not None else None
    request = urllib.request.Request('http://127.0.0.1:8080/api/v1/auths' + value['path'], data=body,
        method=value['method'], headers={'Authorization':'Bearer ' + value['token'], 'Content-Type':'application/json'})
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
        h.require(token and not any(x.isspace() for x in token), 'Enter a native administrator bearer token')
        self.c, self.token = c, token
    def request(self, method, path, data=None):
        try:
            result = h.compose(self.c, 'ai', 'exec', '-T', 'webui', 'python', '-c', TRANSPORT, capture=True,
                               stdin_text=json.dumps({'method': method, 'path': path, 'data': data, 'token': self.token}))
            return json.loads(result)
        except (ValueError, subprocess.CalledProcessError):
            raise h.SafetyError('WebUI admin API failed; check native credentials and readiness') from None


@dataclass
class Plan:
    before: dict = field(repr=False)
    desired: dict = field(repr=False)
    role: str


def plan(api, domain, client):
    before = api.request('GET', '/admin/config/oauth')
    role = api.request('GET', '/admin/config').get('DEFAULT_USER_ROLE')
    h.require(role == 'pending', 'Set default new-user role to pending before enabling OAuth signup')
    h.require(before.get('ENABLE_OAUTH_PERSISTENT_CONFIG') is True, 'Deploy persistent OAuth configuration support first')
    desired = {'ENABLE_OAUTH': True, 'ENABLE_OAUTH_SIGNUP': True, 'OAUTH_MERGE_ACCOUNTS_BY_EMAIL': False,
               'OAUTH_AUTO_REDIRECT': False, 'OAUTH_ALLOWED_DOMAINS': '*',
               'ENABLE_OAUTH_ROLE_MANAGEMENT': False, 'ENABLE_OAUTH_GROUP_MANAGEMENT': False,
               'OAUTH_PROVIDER_NAME': 'Authentik', 'OPENID_PROVIDER_URL': f'https://auth.{domain}/application/o/ai/.well-known/openid-configuration',
               'OAUTH_CLIENT_ID': client['clientId'], 'OAUTH_CLIENT_SECRET': client['clientSecret'],
               'OPENID_REDIRECT_URI': f'https://ai.{domain}/oauth/oidc/callback',
               'OAUTH_SCOPES': 'openid profile email', 'OAUTH_CODE_CHALLENGE_METHOD': 'S256',
               'OAUTH_TOKEN_ENDPOINT_AUTH_METHOD': 'client_secret_basic',
               'OAUTH_EMAIL_CLAIM': 'email', 'OAUTH_USERNAME_CLAIM': 'name', 'OAUTH_SUB_CLAIM': 'sub'}
    configured = before.get('OPENID_PROVIDER_URL') or before.get('OAUTH_CLIENT_ID') or before.get('OAUTH_CLIENT_SECRET')
    h.require(not configured or all(before.get(k) == v for k, v in desired.items()),
              'Existing native WebUI OAuth configuration conflicts; no automatic replacement')
    return Plan(before, desired, role)


def apply(api, domain, client, reviewed):
    h.require(plan(api, domain, client) == reviewed, 'WebUI OAuth settings changed after review')
    if any(reviewed.before.get(k) != v for k, v in reviewed.desired.items()):
        api.request('POST', '/admin/config/oauth', reviewed.desired)
    after = plan(api, domain, client)
    h.require(all(after.before.get(k) == v for k, v in reviewed.desired.items()), 'WebUI OAuth readback incomplete')
