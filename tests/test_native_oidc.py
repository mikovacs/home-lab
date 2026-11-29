"""Native identity reconciliation never widens redirects or silently rotates secrets."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import native_oidc as m
import homelab as h


class Identity:
    def __init__(self):
        self.rows = {
            '/flows/instances/': [{'pk': str(i), 'slug': name} for i, name in enumerate((
                'default-provider-authorization-implicit-consent', 'default-authentication-flow', 'default-provider-invalidation-flow'))],
            '/propertymappings/provider/scope/': [{'pk': scope, 'scope_name': scope, 'managed': 'goauthentik.io/providers/oauth2/scope-' + scope}
                                                for scope in ('openid', 'profile', 'email')],
            '/crypto/certificatekeypairs/': [{'pk': 'key'}],
            '/core/groups/': [{'pk': name, 'name': name, 'is_superuser': False} for name in ('homelab-admins', 'homelab-users', 'ai-users', 'family-users')],
            '/core/users/': [{'pk': 4, 'email': 'owner@example.test', 'is_active': True}],
            '/core/applications/?superuser_full_list=true': [], '/providers/oauth2/': [],
            '/policies/bindings/?target=app': [],
        }
        self.writes = []; self.fail_binding = False
    def listing(self, path): return deepcopy(self.rows[path])
    def request(self, method, path, data):
        self.writes.append((method, path, deepcopy(data)))
        if path == '/policies/bindings/' and self.fail_binding: raise h.SafetyError('Interrupted')
        row = deepcopy(data)
        if path == '/providers/oauth2/':
            row.update(pk=1, client_secret='********'); target = path
        elif path == '/core/applications/':
            row['pk'] = 'app'; target = '/core/applications/?superuser_full_list=true'
        else: target = '/policies/bindings/?target=app'
        self.rows[target].append(row)
        return deepcopy(row)


class NativeIdentityTests(unittest.TestCase):
    def review(self, api, app='files'):
        return m.plan(api, 'example.test', app, 'key', 'owner@example.test')

    def test_radarr_exact_username_disambiguates_shared_recovery_email(self):
        api = Identity()
        api.rows['/core/users/'] = [
            {'pk': 4, 'username': 'akadmin', 'email': 'owner@example.test', 'is_active': True},
            {'pk': 6, 'username': 'mikovacs', 'email': 'owner@example.test', 'is_active': True},
        ]
        with self.assertRaises(h.SafetyError): self.review(api, 'radarr')
        reviewed = m.plan(api, 'example.test', 'radarr', 'key', 'owner@example.test', 'mikovacs')
        self.assertEqual(reviewed.principals, [('user', 6)])
        with self.assertRaises(h.SafetyError):
            m.plan(api, 'example.test', 'radarr', 'key', 'wrong@example.test', 'mikovacs')

    def test_creation_resume_private_files_and_idempotency(self):
        self.check_creation_resume('files')

    def test_family_provider_resume_preserves_credentials(self):
        self.check_creation_resume('family')

    def check_creation_resume(self, app):
        api = Identity()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / (app + '-oidc.json')
            client = m.credentials(path)
            review = self.review(api, app)
            api.fail_binding = True
            with self.assertRaises(h.SafetyError): m.apply(api, 'example.test', app, 'key', '', review, path, client)
            self.assertFalse(path.exists())
            pending = path.with_name(path.name + '.pending')
            self.assertEqual(pending.stat().st_mode & 0o777, 0o600)
            self.assertEqual(m.credentials(pending), client)
            api.fail_binding = False
            issuer = m.apply(api, 'example.test', app, 'key', '', self.review(api, app), path, client)
            self.assertEqual(issuer, 'https://auth.example.test/application/o/' + app + '/')
            self.assertFalse(pending.exists()); self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            count = len(api.writes)
            m.apply(api, 'example.test', app, 'key', '', self.review(api, app), path, client)
            self.assertEqual(len(api.writes), count)
            self.assertNotIn(client['clientSecret'], repr(self.review(api, app)))

    def test_family_exact_callback_groups_and_no_logout_wildcard(self):
        review = self.review(Identity(), 'family')
        self.assertEqual(review.slug, 'family')
        self.assertEqual(review.principals, [('group', 'homelab-admins'), ('group', 'family-users')])
        self.assertEqual(review.desired['redirect_uris'], [{'matching_mode': 'strict',
            'url': 'https://family.example.test/auth/oidc/callback', 'redirect_uri_type': 'authorization'}])
        self.assertEqual(review.desired['client_type'], 'confidential')
        self.assertEqual(review.desired['signing_key'], 'key')

    def test_radarr_exact_https_login_logout_and_one_user(self):
        review = self.review(Identity(), 'radarr')
        self.assertEqual(review.slug, 'radarr-oidc')
        self.assertEqual(review.principals, [('user', 4)])
        self.assertEqual(review.desired['sub_mode'], 'user_email')
        self.assertEqual([x['url'] for x in review.desired['redirect_uris']], [
            'https://radarr.example.test/signin-oidc', 'https://radarr.example.test/signout-callback-oidc'])
        self.assertTrue(all(x['matching_mode'] == 'strict' for x in review.desired['redirect_uris']))

    def test_conflicting_redirect_binding_and_superuser_group_refused(self):
        api = Identity(); desired = self.review(api).desired
        api.rows['/providers/oauth2/'] = [{**desired, 'pk': 1, 'client_id': 'existing', 'redirect_uris': []}]
        with self.assertRaises(h.SafetyError): self.review(api)
        api.rows['/providers/oauth2/'] = []
        api.rows['/core/groups/'][0]['is_superuser'] = True
        with self.assertRaises(h.SafetyError): self.review(api)
        self.assertEqual(api.writes, [])

    def test_private_file_permissions_and_symlink_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'credentials'
            path.write_text('{"clientId":"id","clientSecret":"secret"}')
            path.chmod(0o644)
            with self.assertRaises(h.SafetyError): m.credentials(path)
            other = Path(temporary) / 'alias'; other.symlink_to(path)
            with self.assertRaises(h.SafetyError): m.credentials(other)
