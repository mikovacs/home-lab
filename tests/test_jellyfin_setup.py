"""Native onboarding fixtures cover conflict handling and ambiguous writes."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import jellyfin_setup as m
from media_setup import NativeHTTPError


class API:
    def __init__(self):
        self.headers = {}; self.shared = {'completed': False}; self.owner_password = None
        self.users = [{'Id': 'owner-id', 'Name': 'initial', 'Policy': {'IsAdministrator': True}}]
        self.passwords = {}; self.folders = []; self.calls = []; self.fail_after = None
        self.network = {'LocalNetworkSubnets': [], 'KnownProxies': [], 'EnableUPnP': True, 'AutoDiscovery': True, 'Unrelated': 'retain'}
    @property
    def completed(self): return self.shared['completed']
    @completed.setter
    def completed(self, value): self.shared['completed'] = value
    def request(self, method, path, data=None, query=None):
        self.calls.append((method, path, deepcopy(data), deepcopy(query)))
        result = self.dispatch(method, path, data, query)
        if method == 'POST' and self.fail_after == path:
            self.fail_after = None
            raise ConnectionError('Simulated lost acknowledgement')
        return deepcopy(result)
    def dispatch(self, method, path, data, query):
        if path == '/System/Info/Public': return {'StartupWizardCompleted': self.completed}
        if path == '/Startup/User':
            if method == 'GET': return {'Name': self.users[0]['Name']}
            if self.owner_password: raise NativeHTTPError(403)
            self.users[0]['Name'] = data['Name']; self.owner_password = data['Password']; self.passwords[data['Name']] = data['Password']; return None
        if path == '/Users/AuthenticateByName':
            if self.passwords.get(data['Username']) != data['Pw']: raise NativeHTTPError(401)
            return {'AccessToken': 'private-session-token', 'User': next(x for x in self.users if x['Name'] == data['Username'])}
        if path == '/Startup/Complete': self.completed = True; return None
        if path == '/Sessions/Logout': return None
        if path == '/Library/VirtualFolders':
            if method == 'GET': return self.folders
            self.folders.append({'ItemId': str(len(self.folders) + 1), 'Name': query['name'],
                                 'CollectionType': query['collectionType'], 'Locations': [query['paths']], 'LibraryOptions': data['LibraryOptions']})
            return None
        if path == '/System/Configuration/network':
            if method == 'GET': return self.network
            self.network = deepcopy(data); return None
        if path == '/Users': return self.users
        if path == '/Users/New':
            self.passwords[data['Name']] = data['Password']
            self.users.append({'Id': 'viewer-id', 'Name': data['Name'], 'Policy': {'IsAdministrator': False, 'EnableAllFolders': True, 'Other': 'retain'}})
            return self.users[-1]
        if path.endswith('/Policy'):
            self.users[-1]['Policy'] = deepcopy(data); return None
        if path == '/Users/Password': self.passwords[self.users[-1]['Name']] = data['NewPw']; return None
        raise AssertionError((method, path))


class JellyfinTests(unittest.TestCase):
    def test_owner_resumes_after_password_write_without_resetting_existing_owner(self):
        api = API(); api.fail_after = '/Startup/User'
        with self.assertRaises(ConnectionError): m.bootstrap(api, 'owner', 'private-owner-password')
        m.bootstrap(api, 'owner', 'private-owner-password')
        self.assertTrue(api.completed)
        before = len([x for x in api.calls if x[0] == 'POST' and x[1].startswith('/Startup')])
        m.bootstrap(api, 'owner', 'private-owner-password')
        self.assertEqual(before, len([x for x in api.calls if x[0] == 'POST' and x[1].startswith('/Startup')]))
        with self.assertRaises(h.SafetyError): m.bootstrap(api, 'other', 'replacement-password')
        self.assertEqual(api.owner_password, 'private-owner-password')

    def test_library_interruption_reconciles_without_scan_or_duplicates(self):
        api = API(); api.fail_after = '/Library/VirtualFolders'
        with self.assertRaises(ConnectionError): m.library_apply(api, m.library_plan(api))
        m.library_apply(api, m.library_plan(api)); m.library_apply(api, m.library_plan(api))
        self.assertEqual(len(api.folders), 2)
        writes = [x for x in api.calls if x[:2] == ('POST', '/Library/VirtualFolders')]
        self.assertEqual(len(writes), 2)
        self.assertTrue(all(x[3]['refreshLibrary'] == 'false' for x in writes))
        self.assertTrue(all(not x[2]['LibraryOptions']['SaveSubtitlesWithMedia'] for x in writes))
        api.folders[0]['Locations'].append('/other')
        with self.assertRaises(h.SafetyError): m.library_plan(api)

    def test_network_conflict_and_user_privilege_boundaries(self):
        api = API(); c = {'LAN_IP': '192.168.20.2', 'LAN_CIDR': '192.168.20.0/24', 'TRAEFIK_PROXY_IP': '172.20.0.2'}
        m.network_apply(api, c, m.network_plan(api, c))
        self.assertEqual(api.network['KnownProxies'], ['172.20.0.2'])
        self.assertEqual(api.network['Unrelated'], 'retain')
        api.network['KnownProxies'] = ['172.20.0.0/16']
        with self.assertRaises(h.SafetyError): m.network_plan(api, c)
        m.library_apply(api, m.library_plan(api))
        with self.assertRaises(h.SafetyError): m.viewer_plan(api, 'initial', ['1'])

    def test_viewer_creation_resumes_after_every_write_with_private_recovery(self):
        for boundary in ('/Users/New', '/Users/viewer-id/Policy', '/Users/Password'):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as temporary:
                api = API(); m.library_apply(api, m.library_plan(api)); api.fail_after = boundary
                c = {'SECRETS_ROOT': str(Path(temporary).resolve())}
                with self.assertRaises(ConnectionError): m.create_viewer(api, api, c, 'viewer', 'private-viewer-password', ['1'])
                pending = list(Path(temporary).glob('*.pending'))
                self.assertEqual(len(pending), 1); self.assertEqual(pending[0].stat().st_mode & 0o777, 0o600)
                self.assertNotIn('private-viewer-password', pending[0].read_text())
                m.create_viewer(api, api, c, 'viewer', 'private-viewer-password', ['1'])
                self.assertEqual(len(api.users), 2); self.assertFalse(list(Path(temporary).glob('*.pending')))
                policy = api.users[-1]['Policy']
                self.assertFalse(policy['EnableAllFolders']); self.assertEqual(policy['EnabledFolders'], ['1'])
                self.assertFalse(policy['EnableContentDeletion']); self.assertFalse(policy['EnableRemoteAccess'])
                self.assertEqual(policy['Other'], 'retain')
                with self.assertRaises(h.SafetyError): m.create_viewer(api, api, c, 'viewer', 'another-long-password', ['1'])
