"""Native Radarr OIDC configuration using the pinned host-config API."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import homelab as h
from radarr_proxy import address


@dataclass
class Plan:
    before: dict = field(repr=False)
    after: dict = field(repr=False)
    changes: list


def plan(api, c, client, email):
    proxy = str(address(c.get('TRAEFIK_PROXY_IP', '')))
    h.require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email), 'Choose the provider-bound user email')
    before = api.request('GET', '/config/host')
    desired = {'authenticationMethod': 'oidc', 'authenticationRequired': 'enabled',
               'oidcAuthority': 'https://auth.' + c['DOMAIN'] + '/application/o/radarr-oidc/',
               'oidcClientId': client['clientId'], 'oidcUserIdentifier': email, 'oidcScopes': 'openid profile email'}
    h.require(set(desired) | {'oidcClientSecret', 'trustedNetworks'} <= set(before), 'Unsupported Radarr native OIDC schema')
    h.require(before.get('id') == 1 and before['trustedNetworks'] in (proxy, proxy + '/32'),
              'Pin/recreate and verify the single trusted proxy with r before native OIDC activation')
    h.require(before['authenticationRequired'] == 'enabled' and before['authenticationMethod'] in ('forms', 'oidc'),
              'Establish required native authentication first; no bypass or external-auth conversion is automated')
    for key in ('oidcAuthority', 'oidcClientId', 'oidcUserIdentifier', 'oidcScopes'):
        h.require(before[key] in ('', desired[key]), 'Existing native OIDC conflicts in ' + key)
    existing_secret = before['oidcClientSecret']
    h.require(not existing_secret or all(before[key] == desired[key] for key in ('oidcAuthority', 'oidcClientId', 'oidcUserIdentifier')),
              'An existing masked secret cannot be adopted without matching provider identity')
    after = {**deepcopy(before), **desired, 'oidcClientSecret': existing_secret or client['clientSecret']}
    return Plan(before, after, [key for key in after if after[key] != before.get(key)])


def discovery(c, issuer):
    try:
        result = h.compose(c, 'media', 'exec', '-T', 'radarr', 'curl', '--disable', '--fail', '--silent',
                           '--max-time', '20', '--max-filesize', '1048576', issuer + '.well-known/openid-configuration', capture=True)
        metadata = json.loads(result)
    except (subprocess.CalledProcessError, ValueError):
        raise h.SafetyError('Native Radarr TLS discovery failed; inspect local DNS/identity readiness') from None
    host = 'auth.' + c['DOMAIN']
    h.require(metadata.get('issuer') == issuer and all(urlsplit(metadata.get(key, '')).scheme == 'https'
              and urlsplit(metadata.get(key, '')).hostname == host
              for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri')), 'Unexpected OIDC discovery endpoints')


def apply(api, c, client, email, reviewed):
    h.require(plan(api, c, client, email) == reviewed, 'Radarr configuration changed after review')
    discovery(c, reviewed.after['oidcAuthority'])
    if reviewed.changes:
        root = Path(c['SECRETS_ROOT'])
        h.require(root.is_dir() and root.resolve() == root and root.stat().st_mode & 0o077 == 0, 'Private recovery directory required')
        backup = root / 'radarr-before-native-oidc.json'
        h.require(not backup.is_symlink(), 'Recovery snapshot cannot be symlinked')
        if backup.exists():
            h.require(backup.stat().st_mode & 0o077 == 0 and json.loads(backup.read_text()) == reviewed.before,
                      'Existing recovery snapshot differs; retain it and review the changed configuration')
        else: h.atomic(backup, json.dumps(reviewed.before) + '\n', 0o600)
        api.request('PUT', '/config/host/1', reviewed.after)
    after = plan(api, c, client, email)
    h.require(not after.changes, 'Native OIDC settings did not persist; inspect before retrying')
