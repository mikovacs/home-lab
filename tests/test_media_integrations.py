"""Provider reconciliation against native schema fixtures; never real accounts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import media_integrations as m


class API:
    def __init__(self, app):
        self.app = app
        self.headers = {'X-Api-Key': app + '-private-api-key'}
        self.rows = {'/downloadclient': [], '/applications': [], '/indexer': []}
        self.calls = []
        self.fail_test = False
        self.fail_create = False

    def request(self, method, path, data=None):
        self.calls.append((method, path, deepcopy(data)))
        if path.endswith('/schema'):
            if path.startswith('/downloadclient'):
                names = ['host', 'port', 'useSsl', 'username', 'password', 'movieCategory' if self.app == 'radarr' else 'tvCategory']
                return [{'implementation': 'QBittorrent', 'configContract': 'QBittorrentSettings',
                         'priority': 1, 'fields': [{'name': x, 'value': None} for x in names]}]
            return [{'implementation': app, 'configContract': app + 'Settings',
                     'fields': [{'name': name, 'value': None} for name in ('baseUrl', 'prowlarrUrl', 'apiKey')]}
                    for app in ('Radarr', 'Sonarr')]
        if method == 'GET': return deepcopy(self.rows[path])
        if path.endswith('/test'):
            if self.fail_test: raise h.SafetyError('Connection failed')
            return {}
        if method == 'POST':
            if self.fail_create: raise h.SafetyError('Interrupted create')
            row = deepcopy(data); row['id'] = len(self.rows[path]) + 1
            for entry in row.get('fields', []):
                if entry['name'] in ('password', 'apiKey'): entry['value'] = '********'
            self.rows[path].append(row)
            return deepcopy(row)
        if method == 'PUT': return deepcopy(data)
        raise AssertionError('Unexpected operation')


class IntegrationTests(unittest.TestCase):
    def clients(self):
        return {app: API(app) for app in ('radarr', 'sonarr')}, API('prowlarr')

    def setup_connections(self, arrs, p):
        review = m.plan(arrs, p, 'owner', 'private-password')
        return m.apply(arrs, p, 'owner', 'private-password', review)

    def test_fresh_connections_use_internal_urls_no_cleanup_and_no_secret_preview(self):
        arrs, p = self.clients()
        review = m.plan(arrs, p, 'owner', 'private-password')
        text = '\n'.join(m.summary(review)) + repr(review[0])
        self.assertNotIn('private-password', text); self.assertNotIn('private-api-key', text)
        result = m.apply(arrs, p, 'owner', 'private-password', review)
        self.assertTrue(all(not item.create for item in result))
        for app in ('radarr', 'sonarr'):
            row = arrs[app].rows['/downloadclient'][0]
            self.assertFalse(row['removeCompletedDownloads']); self.assertFalse(row['removeFailedDownloads'])
            self.assertEqual(m.fields(row)['host'], 'qbittorrent')
            self.assertEqual(m.fields(row)['movieCategory' if app == 'radarr' else 'tvCategory'], 'movies' if app == 'radarr' else 'tv')
        self.assertEqual([r['syncLevel'] for r in p.rows['/applications']], ['addOnly', 'addOnly'])

    def test_rerun_tests_stored_masked_credentials_without_replacing_them(self):
        arrs, p = self.clients(); self.setup_connections(arrs, p)
        for api in (*arrs.values(), p): api.calls.clear()
        self.setup_connections(arrs, p)
        for api in (*arrs.values(), p):
            self.assertTrue(all(method == 'GET' or path.endswith('/test') for method, path, _ in api.calls))
            for method, path, body in api.calls:
                if path.endswith('/test'): self.assertGreater(body['id'], 0)

    def test_all_conflicts_are_found_before_any_mutation(self):
        arrs, p = self.clients(); self.setup_connections(arrs, p)
        p.rows['/applications'][-1]['syncLevel'] = 'fullSync'
        for api in (*arrs.values(), p): api.calls.clear()
        with self.assertRaises(h.SafetyError): m.plan(arrs, p, 'owner', 'private-password')
        self.assertTrue(all(method == 'GET' for api in (*arrs.values(), p) for method, _, _ in api.calls))

    def test_failed_connection_test_prevents_all_provider_creation(self):
        arrs, p = self.clients(); review = m.plan(arrs, p, 'owner', 'private-password')
        p.fail_test = True
        with self.assertRaises(h.SafetyError): m.apply(arrs, p, 'owner', 'private-password', review)
        self.assertTrue(all(not api.rows['/downloadclient'] and not api.rows['/applications'] for api in (*arrs.values(), p)))

    def test_interrupted_creation_is_reconciled_and_changed_inventory_is_rejected(self):
        arrs, p = self.clients(); review = m.plan(arrs, p, 'owner', 'private-password')
        arrs['sonarr'].fail_create = True
        with self.assertRaises(h.SafetyError): m.apply(arrs, p, 'owner', 'private-password', review)
        arrs['sonarr'].fail_create = False
        self.setup_connections(arrs, p)
        self.assertEqual(len(arrs['radarr'].rows['/downloadclient']), 1)
        review = m.plan(arrs, p, 'owner', 'private-password')
        p.rows['/indexer'] = [{'id': 7, 'enable': True, 'name': 'personal'}]
        with self.assertRaises(h.SafetyError): m.apply(arrs, p, 'owner', 'private-password', review)

    def test_duplicate_provider_and_dangerous_cleanup_are_rejected(self):
        arrs, p = self.clients(); self.setup_connections(arrs, p)
        row = arrs['radarr'].rows['/downloadclient'][0]
        row['removeCompletedDownloads'] = True
        with self.assertRaises(h.SafetyError): m.plan(arrs, p, 'owner', 'private-password')
        row['removeCompletedDownloads'] = False
        arrs['radarr'].rows['/downloadclient'].append(deepcopy(row))
        with self.assertRaises(h.SafetyError): m.plan(arrs, p, 'owner', 'private-password')

    def test_sync_is_targeted_and_verified_from_destination_objects(self):
        arrs, p = self.clients(); self.setup_connections(arrs, p)
        p.rows['/indexer'] = [{'id': 7, 'enable': True, 'name': 'personal'}]
        for api in arrs.values():
            api.rows['/indexer'] = [{'fields': [{'name': 'baseUrl', 'value': 'http://prowlarr:9696/7/'}]}]
        review = m.plan(arrs, p, 'owner', 'private-password')
        self.assertEqual(m.sync(p, arrs, review), {'radarr': ['7'], 'sonarr': ['7']})
        self.assertFalse(any(path == '/command' for _, path, _ in p.calls))
        self.assertEqual([path for method, path, _ in p.calls if method == 'PUT'], ['/applications/1', '/applications/2'])
        arrs['sonarr'].rows['/indexer'] = []
        with self.assertRaises(h.SafetyError): m.verify_sync(arrs, p.rows['/indexer'])
