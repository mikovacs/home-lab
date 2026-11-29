"""No live identity requests: interrupted creation and least-privilege regression tests."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import identity_users as m


class API:
    def __init__(self):
        self.groups = [{'pk': name, 'name': name, 'is_superuser': False} for name in m.GROUPS]
        self.users = []
        self.writes = []
        self.fail_password = False
    def listing(self, path):
        return deepcopy(self.groups if path == '/core/groups/' else self.users)
    def request(self, method, path, data):
        self.writes.append((method, path, deepcopy(data)))
        if path == '/core/users/':
            user = dict(data, pk=1, is_superuser=False); self.users.append(user); return deepcopy(user)
        if path.endswith('/set_password/'):
            if self.fail_password: raise h.SafetyError('Interrupted')
            return {}
        self.users[0].update(deepcopy(data)); return deepcopy(self.users[0])


class UserTests(unittest.TestCase):
    def plan(self, api, groups=None):
        return m.plan(api, 'alice', 'alice@example.test', ['family-users'] if groups is None else groups)

    def test_interrupted_creation_remains_disabled_and_resumes(self):
        api = API(); api.fail_password = True
        with self.assertRaises(h.SafetyError): m.apply(api, self.plan(api), 'a-strong-password-123')
        self.assertFalse(api.users[0]['is_active']); self.assertEqual(api.users[0]['groups'], [])
        api.fail_password = False
        m.apply(api, self.plan(api), 'a-strong-password-123')
        self.assertTrue(api.users[0]['is_active']); self.assertEqual(api.users[0]['groups'], ['family-users'])
        self.assertNotIn(m.MARKER, api.users[0]['attributes'])
        count = len(api.writes); m.apply(api, self.plan(api)); self.assertEqual(count, len(api.writes))
        self.assertEqual(sum(path == '/core/users/' for _, path, _ in api.writes), 1)

    def test_replaces_managed_grants_preserves_other_groups_and_password(self):
        api = API(); m.apply(api, self.plan(api), 'a-strong-password-123')
        api.users[0]['groups'] += ['external-group', 'homelab-admins']
        count = len(api.writes)
        m.apply(api, self.plan(api, ['radarr-users']))
        self.assertEqual(api.users[0]['groups'], ['external-group', 'radarr-users'])
        self.assertEqual(api.writes[count:][0][2], {'groups': ['external-group', 'radarr-users']})
        self.assertEqual(len(api.writes[count:]), 1)

    def test_conflict_and_privilege_guards(self):
        api = API(); review = self.plan(api)
        api.groups[0]['is_superuser'] = True
        with self.assertRaises(h.SafetyError): m.apply(api, review, 'a-strong-password-123')
        self.assertFalse(api.writes)
        api.groups[0]['is_superuser'] = False; api.groups[0]['parent'] = 'dangerous-parent'
        with self.assertRaises(h.SafetyError): self.plan(api)
        api.groups[0].pop('parent'); api.groups[0]['parents'] = ['dangerous-parent']
        with self.assertRaises(h.SafetyError): self.plan(api)

    def test_disabled_and_recovery_users_are_not_reset(self):
        api = API(); m.apply(api, self.plan(api), 'a-strong-password-123'); api.users[0]['is_active'] = False
        with self.assertRaises(h.SafetyError): self.plan(api)
        with self.assertRaises(h.SafetyError): m.plan(api, 'akadmin', 'a@example.test', [])
        with self.assertRaises(h.SafetyError): self.plan(API(), ['unknown-group'])

    def test_duplicate_email_and_concurrent_membership_change(self):
        api = API(); m.apply(api, self.plan(api), 'a-strong-password-123')
        review = self.plan(api); api.users[0]['groups'] = []
        with self.assertRaises(h.SafetyError): m.apply(api, review)
        with self.assertRaises(h.SafetyError): m.plan(api, 'bob', 'ALICE@example.test', [])
