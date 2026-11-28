"""Native scoped grants are reviewed, resumable and never edit filesystem permissions."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import files_setup as f
import homelab as h
from media_setup import NativeHTTPError


class API:
    def __init__(self):
        self.user = {'username': 'reader', 'permissions': {'admin': False, 'share': False},
                     'scopes': [{'name': 'Shared', 'scope': '/', 'quota': {'maxBytes': 4096}}]}
        self.writes = []; self.interrupt = False
    def request(self, method, path, data=None, query=None):
        if method == 'GET':
            if query['username'] == 'self': return {'permissions': {'admin': True}}
            return deepcopy(self.user)
        self.writes.append(deepcopy(data)); self.user['scopes'] = deepcopy(data['data']['scopes'])
        if self.interrupt:
            self.interrupt = False
            raise ConnectionError('Lost write acknowledgement')


class FilesTests(unittest.TestCase):
    def test_fresh_controller_start_requires_rendered_private_bootstrap(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'secrets').mkdir(mode=0o700)
            (root / 'appdata/files').mkdir(parents=True); (root / 'runtime').mkdir()
            c = {'SECRETS_ROOT': str(root / 'secrets'), 'APPDATA_ROOT': str(root / 'appdata'), 'RUNTIME_ROOT': str(root / 'runtime')}
            with self.assertRaises(h.SafetyError): f.require_initial_owner(c)
            f.prepare_bootstrap(c, 'owner', 'private-initial-password')
            with self.assertRaises(h.SafetyError): f.require_initial_owner(c)
            config = root / 'runtime/files.yaml'
            h.atomic(config, json.dumps({'auth': {'methods': {'password': {'adminUsername': 'owner', 'adminPassword': 'private-initial-password'}}}}), 0o600)
            f.require_initial_owner(c)
            pending = f.bootstrap_path(c); pending.rename(pending.with_suffix('.verified'))
            with self.assertRaises(h.SafetyError): f.require_initial_owner(c)
            (root / 'appdata/files/database.sqlite').write_bytes(b'existing database')
            f.require_initial_owner(c)

    def test_bootstrap_preserves_existing_data_and_resumes_private_cleanup(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'secrets').mkdir(mode=0o700)
            data = root / 'appdata/files'; data.mkdir(parents=True)
            c = {'SECRETS_ROOT': str(root / 'secrets'), 'APPDATA_ROOT': str(root / 'appdata')}
            f.prepare_bootstrap(c, 'owner', 'private-initial-password')
            f.prepare_bootstrap(c, 'owner', 'private-initial-password')
            pending = f.bootstrap_path(c)
            self.assertEqual(pending.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(h.SafetyError): f.prepare_bootstrap(c, 'owner', 'different-private-password')
            database = data / 'database.sqlite'; database.write_bytes(b'existing application database')
            api = Mock(); api.request.return_value = {'username': 'owner', 'permissions': {'admin': True}}
            f.verify_bootstrap(c, api); api.logout.assert_called_once()
            pending.rename(pending.with_suffix('.verified'))
            f.verify_bootstrap(c, api)
            self.assertEqual(database.read_bytes(), b'existing application database')
            pending.with_suffix('.verified').unlink()
            with self.assertRaises(h.SafetyError): f.prepare_bootstrap(c, 'owner', 'private-initial-password')

    def test_bootstrap_refuses_symlinks_and_unverified_owner_cleanup(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'secrets').mkdir(mode=0o700)
            data = root / 'appdata/files'; data.mkdir(parents=True)
            c = {'SECRETS_ROOT': str(root / 'secrets'), 'APPDATA_ROOT': str(root / 'appdata')}
            f.prepare_bootstrap(c, 'owner', 'private-initial-password')
            (data / 'database.sqlite').write_bytes(b'database')
            api = Mock(); api.request.return_value = {'username': 'owner', 'permissions': {'admin': False}}
            with self.assertRaises(h.SafetyError): f.verify_bootstrap(c, api)
            self.assertTrue(f.bootstrap_path(c).exists())
            f.bootstrap_path(c).with_suffix('.verified').symlink_to(root / 'elsewhere')
            with self.assertRaises(h.SafetyError): f.bootstrap_credentials(c)

    def test_scopes_resume_preserves_quota_and_global_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'shared/team').mkdir(parents=True)
            c = {'DATA_ROOT': str(root)}; api = API()
            reviewed = f.plan(api, c, 'reader', 'Shared', '/team')
            api.interrupt = True
            with self.assertRaises(ConnectionError): f.apply(api, reviewed)
            f.apply(api, f.plan(api, c, 'reader', 'Shared', '/team'))
            self.assertEqual(len(api.writes), 1)
            self.assertEqual(api.writes[0]['which'], ['scopes'])
            self.assertEqual(api.user['scopes'][0]['quota'], {'maxBytes': 4096})
            self.assertFalse(api.user['scopes'][0]['permissions']['delete'])
            self.assertFalse(api.user['scopes'][0]['permissions']['modify'])
            self.assertEqual(api.user['permissions'], {'admin': False, 'share': False})

    def test_admin_conflicts_and_unsafe_paths_never_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); (root / 'shared/team').mkdir(parents=True)
            (root / 'shared/link').symlink_to(root / 'shared/team')
            c = {'DATA_ROOT': str(root)}; api = API()
            for path in ('/../team', '//team', '/link', '/missing'):
                with self.subTest(path=path), self.assertRaises(h.SafetyError): f.plan(api, c, 'reader', 'Shared', path)
            reviewed = f.plan(api, c, 'reader', 'Shared', '/team')
            api.user['scopes'] = []
            with self.assertRaises(h.SafetyError): f.apply(api, reviewed)
            api.user['permissions']['admin'] = True
            with self.assertRaises(h.SafetyError): f.plan(api, c, 'reader', 'Shared', '/team')
            self.assertEqual(api.writes, [])

    def test_password_mfa_and_session_never_enter_arguments(self):
        api = f.FilesAPI({})
        with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\n\nprivate.session.token') as call:
            api.login('owner', 'hidden password %', '123456')
            self.assertEqual(call.call_args.args[1:5], ('storage', 'exec', '-T', 'files'))
            self.assertNotIn('hidden', repr(call.call_args.args)); self.assertNotIn('123456', repr(call.call_args.args))
            self.assertIn('hidden%20password%20%25', call.call_args.kwargs['stdin_text'])
        with patch.object(h, 'compose', return_value='HTTP/1.1 204 No Content\n\n') as call:
            api.logout()
            self.assertNotIn('private.session.token', repr(call.call_args.args))
        self.assertEqual(api.headers, {})

    def test_denial_must_be_native_authorization_not_server_failure(self):
        from unittest.mock import Mock
        api = Mock()
        api.request.side_effect = [{}, NativeHTTPError(403)]
        f.probe(api, 'Shared', '/team', '/private')
        for second in ({}, NativeHTTPError(500)):
            api.request.side_effect = [{}, second]
            with self.assertRaises(h.SafetyError): f.probe(api, 'Shared', '/team', '/private')
