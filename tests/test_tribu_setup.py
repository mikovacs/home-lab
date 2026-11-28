"""Tribu SSO adopts matching state and fails closed on conflict or partial writes."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import tribu_setup as t


class Native:
    def __init__(self):
        self.config = dict(enabled=False, preset='generic', button_label='', issuer='', client_id='',
                           scopes='openid profile email', allow_signup=False, disable_password_login=False,
                           client_secret_set=False, ready=False,
                           effective_callback_url='https://family.lab.test/auth/oidc/callback')
        self.writes = []; self.fail_after_write = False; self.discovery_ok = True
    def request(self, method, path, data=None):
        if path.endswith('/test'):
            return dict(ok=self.discovery_ok, issuer=data['issuer'],
                        authorization_endpoint='https://auth.lab.test/application/o/authorize/',
                        token_endpoint='https://auth.lab.test/application/o/token/',
                        jwks_uri='https://auth.lab.test/application/o/family/jwks/')
        if method == 'PUT':
            self.writes.append(deepcopy(data))
            self.config.update({k: v for k, v in data.items() if k != 'client_secret'})
            self.config.update(client_secret_set=True, ready=True)
            if self.fail_after_write: raise h.SafetyError('Lost acknowledgement')
        return deepcopy(self.config)


class TribuSetupTests(unittest.TestCase):
    client = {'clientId': 'test-client', 'clientSecret': 'test-secret'}

    def test_fresh_setup_recovery_and_noop_rerun(self):
        api = Native()
        plan = t.plan(api, 'lab.test', self.client)
        self.assertNotIn('test-secret', repr(plan))
        t.apply(api, 'lab.test', self.client, plan)
        self.assertTrue(api.writes[0]['allow_signup'])
        self.assertFalse(api.writes[0]['disable_password_login'])
        t.apply(api, 'lab.test', self.client, t.plan(api, 'lab.test', self.client))
        self.assertEqual(len(api.writes), 1)

    def test_ambiguous_write_resumes_without_rotating_secret(self):
        api = Native(); api.fail_after_write = True
        with self.assertRaises(h.SafetyError): t.apply(api, 'lab.test', self.client, t.plan(api, 'lab.test', self.client))
        api.fail_after_write = False
        t.apply(api, 'lab.test', self.client, t.plan(api, 'lab.test', self.client))
        self.assertEqual(len(api.writes), 1)

    def test_conflict_callback_and_failed_discovery_do_not_write(self):
        for field, value in [('issuer', 'https://foreign.test/'), ('client_secret_set', True),
                             ('effective_callback_url', 'http://family.lab.test/auth/oidc/callback')]:
            api = Native(); api.config[field] = value
            with self.assertRaises(h.SafetyError): t.plan(api, 'lab.test', self.client)
            self.assertEqual(api.writes, [])
        api = Native(); api.discovery_ok = False
        with self.assertRaises(h.SafetyError): t.apply(api, 'lab.test', self.client, t.plan(api, 'lab.test', self.client))
        self.assertEqual(api.writes, [])

    def test_changed_native_state_after_review_is_rejected(self):
        api = Native(); plan = t.plan(api, 'lab.test', self.client)
        api.config['disable_password_login'] = True
        with self.assertRaises(h.SafetyError): t.apply(api, 'lab.test', self.client, plan)
        self.assertEqual(api.writes, [])
