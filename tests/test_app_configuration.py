"""Native configuration transactions use isolated API fixtures."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import app_configuration as m
import homelab as h


class Arr:
    headers = {'X-Api-Key': 'private-key'}
    def request(self, *args): return {'version': 'fixture'}


class Bazarr:
    def __init__(self):
        self.settings = {'general': {'use_radarr': False, 'use_sonarr': False},
                         'radarr': {'ip': 'localhost', 'apikey': ''}, 'sonarr': {'ip': 'localhost', 'apikey': ''}}
        self.profiles = [{'profileId': 9, 'name': 'Existing personal profile'}]
        self.languages = [{'code2': code, 'enabled': code == 'de'} for code in ('de', 'hu', 'en')]
        self.writes = []
    def request(self, method, path, data=None, **kwargs):
        if method == 'GET':
            return deepcopy({'/system/settings': self.settings, '/system/languages': self.languages,
                             '/system/languages/profiles': self.profiles}[path])
        self.writes.append(deepcopy(data))
        for key, value in data.items():
            if key == 'languages-enabled':
                for language in self.languages: language['enabled'] = language['code2'] in value
            elif key == 'languages-profiles': self.profiles = json.loads(value)
            else:
                _, section, field = key.split('-', 2)
                self.settings[section][field] = {'true': True, 'false': False}.get(str(value), value)


class Jellyfin:
    def __init__(self):
        self.config = {'RemoteClientBitrateLimit': 0, 'Unrelated': ['retain']}
        self.users = [{'Id': 'u', 'Name': 'viewer', 'Policy': {'RemoteClientBitrateLimit': 5000000}}]
        self.writes = []
    def request(self, method, path, data=None):
        if method == 'GET': return deepcopy(self.users if path == '/Users' else self.config)
        self.writes.append(deepcopy(data)); self.config = deepcopy(data)


class AppConfigurationTests(unittest.TestCase):
    def test_bazarr_preserves_profiles_languages_and_is_idempotent(self):
        api = Bazarr(); arrs = {'radarr': Arr(), 'sonarr': Arr()}
        original = deepcopy(api.profiles)
        review = m.bazarr_plan(api, arrs)
        self.assertNotIn('private-key', repr(review))
        m.bazarr_apply(api, arrs, review)
        self.assertEqual(api.profiles[:1], original)
        self.assertTrue(all(x['enabled'] for x in api.languages))
        self.assertEqual(api.profiles[-1]['cutoff'], 1)
        m.bazarr_apply(api, arrs, m.bazarr_plan(api, arrs))
        self.assertEqual(len(api.writes), 1)

    def test_bazarr_conflict_or_concurrent_profile_edit_blocks_write(self):
        api = Bazarr(); arrs = {'radarr': Arr(), 'sonarr': Arr()}
        review = m.bazarr_plan(api, arrs)
        api.profiles.append({'profileId': 10, 'name': 'Concurrent addition'})
        with self.assertRaises(h.SafetyError): m.bazarr_apply(api, arrs, review)
        api.settings['sonarr']['apikey'] = 'existing-personal-key'
        with self.assertRaises(h.SafetyError): m.bazarr_plan(api, arrs)
        self.assertEqual(api.writes, [])

    def test_jellyfin_limit_is_bits_per_stream_preserving_user_overrides(self):
        api = Jellyfin(); users = deepcopy(api.users)
        review = m.jellyfin_plan(api, 10)
        self.assertEqual(review.overrides[0]['limit'], 5000000)
        m.jellyfin_apply(api, 10, review)
        self.assertEqual(api.config, {'RemoteClientBitrateLimit': 10000000, 'Unrelated': ['retain']})
        self.assertEqual(api.users, users)
        m.jellyfin_apply(api, 10, m.jellyfin_plan(api, 10))
        self.assertEqual(len(api.writes), 1)

    def test_jellyfin_concurrent_change_and_invalid_budget_refused(self):
        api = Jellyfin(); review = m.jellyfin_plan(api, 10)
        api.users[0]['Policy']['RemoteClientBitrateLimit'] = 9000000
        with self.assertRaises(h.SafetyError): m.jellyfin_apply(api, 10, review)
        for value in (0, 201, '10'):
            with self.assertRaises(h.SafetyError): m.jellyfin_plan(api, value)
        self.assertEqual(api.writes, [])
