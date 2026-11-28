"""Persistent OAuth settings preserve recovery and block account-merging conflicts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import webui_setup as m
import homelab as h


class API:
    def __init__(self):
        self.config = {'ENABLE_OAUTH_PERSISTENT_CONFIG': True, 'Unrelated': 'retain'}
        self.role = 'pending'; self.writes = []
    def request(self, method, path, data=None):
        if path == '/admin/config': return {'DEFAULT_USER_ROLE': self.role}
        if method == 'GET': return deepcopy(self.config)
        self.writes.append(deepcopy(data)); self.config.update(data)
        return deepcopy(self.config)


class WebUITests(unittest.TestCase):
    def test_oidc_is_persistent_idempotent_and_keeps_recovery_separate(self):
        api = API(); client = {'clientId': 'client', 'clientSecret': 'private-secret'}
        review = m.plan(api, 'example.test', client)
        self.assertNotIn('private-secret', repr(review))
        m.apply(api, 'example.test', client, review)
        m.apply(api, 'example.test', client, m.plan(api, 'example.test', client))
        self.assertEqual(len(api.writes), 1)
        self.assertEqual(api.config['Unrelated'], 'retain')
        self.assertFalse(api.config['OAUTH_MERGE_ACCOUNTS_BY_EMAIL'])
        self.assertFalse(api.config['OAUTH_AUTO_REDIRECT'])
        self.assertFalse(api.config['ENABLE_OAUTH_ROLE_MANAGEMENT'])
        self.assertEqual(api.config['OPENID_REDIRECT_URI'], 'https://ai.example.test/oauth/oidc/callback')

    def test_conflicting_provider_or_automatic_admin_role_blocks_changes(self):
        api = API(); client = {'clientId': 'client', 'clientSecret': 'secret'}
        api.role = 'admin'
        with self.assertRaises(h.SafetyError): m.plan(api, 'example.test', client)
        api.role = 'pending'; api.config['OPENID_PROVIDER_URL'] = 'https://existing.example.test'
        with self.assertRaises(h.SafetyError): m.plan(api, 'example.test', client)
        self.assertEqual(api.writes, [])
