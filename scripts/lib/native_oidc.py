"""Separate confidential native OIDC providers; never repurpose ForwardAuth providers."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import secrets

import homelab as h

APPS = {
    'family': ('family', '/auth/oidc/callback', ('homelab-admins', 'family-users')),
    'files': ('files', '/api/auth/oidc/callback', ('homelab-admins', 'homelab-users')),
    'ai': ('ai', '/oauth/oidc/callback', ('homelab-admins', 'ai-users')),
    'radarr': ('radarr-oidc', '/signin-oidc', ()),
}


@dataclass
class Plan:
    desired: dict = field(repr=False)
    provider: dict = field(repr=False)
    application: dict = field(repr=False)
    bindings: list = field(repr=False)
    principals: list
    slug: str


def one(rows, message):
    h.require(len(rows) == 1, message)
    return rows[0]


def plan(api, domain, app, signing_key, email='', username=''):
    h.require(app in APPS, 'Unsupported native OIDC application')
    slug, callback, groups = APPS[app]
    flows = api.listing('/flows/instances/')
    def flow(name): return one([x for x in flows if x.get('slug') == name], 'Required Authentik flow missing')['pk']
    mappings = api.listing('/propertymappings/provider/scope/')
    scopes = [one([x for x in mappings if x.get('scope_name') == scope
                   and x.get('managed') == 'goauthentik.io/providers/oauth2/scope-' + scope],
                  'Required managed OIDC scope missing: ' + scope)['pk'] for scope in ('openid', 'profile', 'email')]
    redirects = [{'matching_mode': 'strict', 'url': f'https://{app}.{domain}{callback}', 'redirect_uri_type': 'authorization'}]
    if app == 'radarr':
        redirects.append({'matching_mode': 'strict', 'url': f'https://radarr.{domain}/signout-callback-oidc', 'redirect_uri_type': 'logout'})
    desired = {'name': 'HomeLab native - ' + app, 'client_type': 'confidential',
               'grant_types': ['authorization_code'], 'redirect_uris': redirects,
               'authorization_flow': flow('default-provider-authorization-implicit-consent'),
               'authentication_flow': flow('default-authentication-flow'),
               'invalidation_flow': flow('default-provider-invalidation-flow'),
               'property_mappings': sorted(scopes), 'signing_key': signing_key,
               'include_claims_in_id_token': True, 'issuer_mode': 'per_provider',
               'sub_mode': 'user_email' if app == 'radarr' else 'hashed_user_id'}
    certificates = api.listing('/crypto/certificatekeypairs/')
    one([x for x in certificates if x['pk'] == signing_key], 'Selected signing key does not exist')
    principals = []
    if app == 'radarr':
        users = [x for x in api.listing('/core/users/') if x.get('email') == email and x.get('is_active')
                 and (not username or x.get('username') == username)]
        principals = [('user', one(users, 'Choose exactly one active Radarr user by username and email')['pk'])]
    else:
        rows = api.listing('/core/groups/')
        for name in groups:
            group = one([x for x in rows if x.get('name') == name], 'Missing native access group: ' + name)
            h.require(not group.get('is_superuser'), 'Native access groups must not grant superuser authority')
            principals.append(('group', group['pk']))
    apps = [x for x in api.listing('/core/applications/?superuser_full_list=true') if x.get('slug') == slug]
    h.require(len(apps) <= 1, 'Duplicate native application slug')
    application = apps[0] if apps else {}
    providers = [x for x in api.listing('/providers/oauth2/') if x.get('name') == desired['name']
                 or application and x['pk'] == application.get('provider')]
    h.require(len(providers) <= 1, 'Ambiguous native OAuth provider')
    provider = providers[0] if providers else {}
    if provider:
        for key, value in desired.items():
            if key == 'name' and application: continue
            actual = provider.get(key)
            if key in ('property_mappings', 'grant_types'): actual = sorted(actual or [])
            h.require(actual == value, 'Existing native provider conflicts in ' + key + '; no automatic overwrite')
    h.require(not application or provider and application.get('provider') == provider['pk']
              and application.get('policy_engine_mode') == 'any', 'Existing native application conflicts')
    bindings = api.listing('/policies/bindings/?target=' + str(application['pk'])) if application else []
    allowed = set(principals)
    for binding in bindings:
        found = [(key, binding[key]) for key in ('user', 'group') if binding.get(key) is not None]
        h.require(len(found) == 1 and found[0] in allowed and not binding.get('policy')
                  and binding.get('enabled') is True and not binding.get('negate'), 'Conflicting native access binding')
    return Plan(desired, provider, application, bindings, principals, slug)


def credentials(path):
    path = Path(path)
    h.require(path.parent.is_dir() and path.parent.stat().st_mode & 0o077 == 0,
              'OIDC credentials require a private parent directory')
    h.require(not path.is_symlink(), 'OIDC credential file cannot be symlinked')
    if path.exists():
        h.require(path.stat().st_mode & 0o077 == 0, 'OIDC credentials must be mode 0600')
        result = json.loads(path.read_text())
        h.require(result.get('clientId') and result.get('clientSecret'), 'Invalid protected OIDC credentials')
        return result
    return {'clientId': secrets.token_hex(24), 'clientSecret': secrets.token_hex(48)}


def apply(api, domain, app, signing_key, email, reviewed, path, client, username=""):
    h.require(isinstance(client, dict) and all(isinstance(client.get(key), str) and client[key]
              and not any(x.isspace() for x in client[key]) for key in ('clientId', 'clientSecret')),
              'Native client credentials must be nonempty, single-line values')
    h.require(plan(api, domain, app, signing_key, email, username) == reviewed, 'Identity configuration changed after review')
    provider = reviewed.provider
    h.require(not provider or provider.get('client_id') == client['clientId'], 'Protected client ID differs from the native provider')
    path = Path(path)
    h.require(path.parent.is_dir() and path.parent.stat().st_mode & 0o077 == 0,
              'OIDC credentials require a private parent directory')
    if path.exists(): h.require(credentials(path) == client, 'Protected credentials changed after review')
    # Persist the random identity before the provider POST so timeouts are recoverable.
    pending = path.with_name(path.name + '.pending')
    if pending.exists(): h.require(credentials(pending) == client, 'Pending OIDC identity conflicts')
    h.atomic(pending, json.dumps(client) + '\n', 0o600)
    if not provider:
        provider = api.request('POST', '/providers/oauth2/', {**reviewed.desired,
                               'client_id': client['clientId'], 'client_secret': client['clientSecret']})
    application = reviewed.application
    if not application:
        application = api.request('POST', '/core/applications/', {'name': reviewed.desired['name'],
                                  'slug': reviewed.slug, 'provider': provider['pk'], 'policy_engine_mode': 'any'})
    for order, (kind, principal) in enumerate(reviewed.principals):
        if not any(x.get(kind) == principal for x in reviewed.bindings):
            api.request('POST', '/policies/bindings/', {'target': application['pk'], kind: principal,
                        'order': order, 'enabled': True, 'negate': False})
    after = plan(api, domain, app, signing_key, email, username)
    h.require(after.provider.get('client_id') == client['clientId']
              and all(any(x.get(kind) == principal for x in after.bindings) for kind, principal in after.principals),
              'Native OIDC readback incomplete; keep application onboarding pending')
    h.atomic(path, json.dumps(client) + '\n', 0o600)
    pending.unlink()
    return f'https://auth.{domain}/application/o/{reviewed.slug}/'
