"""Reviewed named Authentik users; preserve unrelated groups and recovery accounts."""
from dataclasses import dataclass
import re

import homelab as h

GROUPS = {
    'homelab-admins': 'All managed apps; Files administrator; not Authentik superuser or SSH',
    'homelab-users': 'Homepage, Kuma and Files login (Files folders require native scopes)',
    'radarr-users': 'Radarr proxy; native OIDC additionally requires the selected single user',
    'sonarr-users': 'Sonarr proxy; native login required',
    'prowlarr-users': 'Prowlarr proxy; native login required',
    'torrent-users': 'qBittorrent proxy; native login required',
    'bazarr-users': 'Bazarr proxy; application must be enabled',
    'monitor-users': 'Beszel proxy on private network; native login required',
    'media-users': 'Reserved: no media administration; Jellyfin uses native users',
    'automation-users': 'n8n proxy access; separate native account required',
    'ai-users': 'Open WebUI access; AI must be enabled separately',
    'family-users': 'Tribu OIDC login; household invitation and role remain in Tribu',
}
MARKER = 'homelab_pending_user'


@dataclass
class Plan:
    username: str
    email: str
    groups: list
    before: dict
    after: list


def plan(api, username, email, groups):
    h.require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', username or '') and
              username not in ('akadmin', 'root'), 'Choose a named user, not a recovery/system account')
    h.require(re.fullmatch(r'[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+', email or ''), 'Enter the exact user email')
    h.require(isinstance(groups, list) and len(groups) == len(set(groups)) and set(groups) <= set(GROUPS),
              'Select distinct groups from the displayed catalog')
    rows = api.listing('/core/groups/')
    managed = {}
    for name in GROUPS:
        matches = [x for x in rows if x.get('name') == name]
        h.require(len(matches) == 1 and not matches[0].get('is_superuser') and not matches[0].get('parent') and not matches[0].get('parents'),
                  'Run identity provisioning first; managed groups must be unique, non-superuser and without parents')
        managed[name] = matches[0]['pk']
    users = api.listing('/core/users/')
    matches = [x for x in users if x.get('username') == username]
    h.require(len(matches) <= 1, 'Duplicate username')
    before = matches[0] if matches else {}
    h.require(not any(x.get('email', '').lower() == email.lower() and x.get('username') != username for x in users),
              'Email already belongs to another identity')
    if before:
        h.require(before.get('type') == 'internal' and not before.get('is_superuser') and before.get('email') == email,
                  'Only matching internal non-superuser accounts can be managed; review identity changes manually')
        h.require(before.get('is_active') or before.get('attributes', {}).get(MARKER) is True,
                  'Disabled existing account requires manual review; it will not be reactivated')
    retained = set(before.get('groups', [])) - set(managed.values())
    after = sorted(retained | {managed[name] for name in groups})
    return Plan(username, email, sorted(groups), before, after)


def apply(api, reviewed, password=None):
    h.require(plan(api, reviewed.username, reviewed.email, reviewed.groups) == reviewed,
              'User or group inventory changed after review')
    user = reviewed.before
    pending = not user or user.get('attributes', {}).get(MARKER) is True
    if pending:
        from jellyfin_setup import password_check
        password_check(password or '')
    if not user:
        user = api.request('POST', '/core/users/', {'username': reviewed.username, 'name': reviewed.username,
                           'email': reviewed.email, 'type': 'internal', 'is_active': False, 'groups': [],
                           'attributes': {MARKER: True}})
    path = '/core/users/' + str(user['pk']) + '/'
    if pending:
        # An interruption leaves a disabled, marked account; retry with the same intended password.
        h.require(not user.get('is_active'), 'Pending account unexpectedly active; review manually')
        api.request('POST', path + 'set_password/', {'password': password})
        attributes = dict(user.get('attributes', {})); attributes.pop(MARKER, None)
        api.request('PATCH', path, {'groups': reviewed.after, 'is_active': True, 'attributes': attributes})
    elif user.get('groups', []) != reviewed.after:
        api.request('PATCH', path, {'groups': reviewed.after})
    current = plan(api, reviewed.username, reviewed.email, reviewed.groups)
    h.require(current.before.get('is_active') and sorted(current.before.get('groups', [])) == reviewed.after
              and MARKER not in current.before.get('attributes', {}), 'User readback incomplete; repeat review')
