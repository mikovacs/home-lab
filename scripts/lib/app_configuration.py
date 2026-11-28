"""Targeted native app configuration, with optimistic conflict checks and readback."""
from copy import copy, deepcopy
from dataclasses import dataclass, field
import json

import homelab as h


@dataclass
class BazarrPlan:
    settings: dict = field(repr=False)
    profiles: list = field(repr=False)
    languages: list = field(repr=False)
    changes: dict = field(repr=False)


PROFILE_NAME = 'HomeLab Hungarian with English fallback'


def bazarr_plan(api, arrs):
    settings = api.request('GET', '/system/settings')
    profiles = api.request('GET', '/system/languages/profiles')
    languages = api.request('GET', '/system/languages')
    h.require(isinstance(settings, dict) and isinstance(profiles, list) and isinstance(languages, list), 'Invalid Bazarr configuration response')
    changes = {}
    for app, port in (('radarr', 7878), ('sonarr', 8989)):
        desired = {'ip': app, 'port': port, 'ssl': False, 'base_url': '', 'apikey': arrs[app].headers['X-Api-Key']}
        current = settings.get(app, {})
        h.require(current and settings.get('general') is not None, 'Bazarr connection settings missing')
        configured = bool(current.get('apikey')) or settings['general'].get('use_' + app) is True
        h.require(not configured or all(current.get(k) == v for k, v in desired.items()),
                  'Existing Bazarr ' + app + ' connection conflicts; review without replacing credentials')
        for key, value in desired.items():
            if current.get(key) != value:
                changes['settings-' + app + '-' + key] = str(value).lower() if isinstance(value, bool) else value
        if settings['general'].get('use_' + app) is not True:
            changes['settings-general-use_' + app] = 'true'
    enabled = {x['code2'] for x in languages if x.get('enabled')}
    h.require({'hu', 'en'} <= {x.get('code2') for x in languages}, 'Bazarr does not list Hungarian and English')
    if not {'hu', 'en'} <= enabled: changes['languages-enabled'] = sorted(enabled | {'hu', 'en'})
    existing = [x for x in profiles if x.get('name') == PROFILE_NAME]
    h.require(len(existing) <= 1, 'Duplicate HomeLab language profile')
    profile = {'profileId': existing[0]['profileId'] if existing else max([int(x['profileId']) for x in profiles] + [0]) + 1,
               'name': PROFILE_NAME, 'cutoff': 1, 'mustContain': [], 'mustNotContain': [], 'originalFormat': 0, 'tag': None,
               'items': [{'id': i, 'language': language, 'hi': 'False', 'forced': 'False',
                          'audio_exclude': 'False', 'audio_only_include': 'False'} for i, language in ((1, 'hu'), (2, 'en'))]}
    h.require(not existing or existing[0] == profile, 'Existing HomeLab language profile conflicts; preserve it and review manually')
    if not existing:
        # Bazarr deletes profiles omitted from this endpoint. Always preserve every existing one.
        changes['languages-profiles'] = json.dumps(profiles + [profile])
    return BazarrPlan(settings, profiles, languages, changes)


def bazarr_apply(api, arrs, reviewed):
    h.require(bazarr_plan(api, arrs) == reviewed, 'Bazarr settings changed after review')
    # Prove both routes from Bazarr's own network namespace before enabling them.
    for app, port in (('radarr', 7878), ('sonarr', 8989)):
        probe = copy(arrs[app])
        probe.app = 'bazarr'
        probe.base = f'http://{app}:{port}'
        h.require(probe.request('GET', '/system/status').get('version'), 'Bazarr cannot reach the native arr API')
    if reviewed.changes: api.request('POST', '/system/settings', reviewed.changes, form=True)
    h.require(not bazarr_plan(api, arrs).changes, 'Bazarr settings did not persist')


@dataclass
class ConfigurationPlan:
    before: dict = field(repr=False)
    after: dict = field(repr=False)
    overrides: list = field(default_factory=list, repr=False)


def jellyfin_plan(api, mbps):
    h.require(isinstance(mbps, int) and 1 <= mbps <= 200, 'Choose a per-stream bitrate between 1 and 200 Mbps')
    before = api.request('GET', '/System/Configuration')
    h.require(isinstance(before, dict) and 'RemoteClientBitrateLimit' in before, 'Unsupported Jellyfin configuration schema')
    after = deepcopy(before)
    after['RemoteClientBitrateLimit'] = mbps * 1_000_000
    users = api.request('GET', '/Users')
    h.require(isinstance(users, list), 'Cannot inspect Jellyfin user policies')
    overrides = [{'id': user['Id'], 'name': user.get('Name', ''), 'limit': user.get('Policy', {}).get('RemoteClientBitrateLimit')}
                 for user in users if user.get('Policy', {}).get('RemoteClientBitrateLimit')]
    return ConfigurationPlan(before, after, overrides)


def jellyfin_apply(api, mbps, reviewed):
    h.require(jellyfin_plan(api, mbps) == reviewed, 'Jellyfin settings or user overrides changed after review')
    if reviewed.before != reviewed.after: api.request('POST', '/System/Configuration', reviewed.after)
    h.require(api.request('GET', '/System/Configuration') == reviewed.after, 'Jellyfin settings readback differs; inspect before retrying')


@dataclass
class SubtitleAssignments:
    kind: str
    profile: int
    rows: list


def subtitle_plan(api, kind, ids, profile):
    h.require(kind in ('movies', 'series') and ids and len(ids) <= 500 and len(ids) == len(set(ids))
              and all(type(x) is int and x > 0 for x in ids), 'Choose explicit distinct native movie/series IDs')
    profiles = api.request('GET', '/system/languages/profiles')
    h.require(sum(x.get('profileId') == profile for x in profiles) == 1, 'Choose an existing Bazarr language profile')
    query_key, id_key = ('radarrid', 'radarrId') if kind == 'movies' else ('seriesid', 'sonarrSeriesId')
    rows = []
    for identity in ids:
        result = api.request('GET', '/' + kind, query={query_key + '[]': identity})
        candidates = result.get('data', [])
        h.require(len(candidates) == 1 and candidates[0].get(id_key) == identity, 'Native title mapping is missing or ambiguous')
        item = candidates[0]
        h.require(item.get('profileId') in (None, profile), 'Existing title has a different profile; review it without overwriting')
        rows.append({key: item.get(key) for key in (id_key, 'title', 'path', 'profileId')})
    return SubtitleAssignments(kind, profile, rows)


def subtitle_apply(api, ids, reviewed):
    h.require(subtitle_plan(api, reviewed.kind, ids, reviewed.profile) == reviewed, 'Subtitle mappings changed after review')
    query_key, id_key = ('radarrid', 'radarrId') if reviewed.kind == 'movies' else ('seriesid', 'sonarrSeriesId')
    for row in reviewed.rows:
        if row['profileId'] != reviewed.profile:
            api.request('POST', '/' + reviewed.kind, {query_key: [row[id_key]], 'profileid': [str(reviewed.profile)]}, form=True)
    after = subtitle_plan(api, reviewed.kind, ids, reviewed.profile)
    h.require(all(row['profileId'] == reviewed.profile for row in after.rows), 'Profile assignments did not persist')
