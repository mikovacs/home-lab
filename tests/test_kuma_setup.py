"""Kuma protocol fixtures: no live services and no real notification sends."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import kuma_setup as m
import homelab as h


class Kuma:
    def __init__(self):
        self.data = {'monitors': {}, 'notifications': []}; self.calls = []; self.fail_test = False
    def snapshot(self): return deepcopy(self.data)
    def call(self, event, *args):
        self.calls.append((event, deepcopy(args)))
        if event == 'add':
            row = deepcopy(args[0]); row['id'] = len(self.data['monitors']) + 1
            self.data['monitors'][str(row['id'])] = row
            return {'monitorID': row['id']}
        if event == 'getMonitor': return {'monitor': deepcopy(self.data['monitors'][str(args[0])])}
        if event == 'editMonitor': self.data['monitors'][str(args[0]['id'])] = deepcopy(args[0]); return {}
        if event == 'testNotification':
            if self.fail_test: raise h.SafetyError('Test failed')
            return {}
        if event == 'addNotification':
            row = {'id': 1, 'name': args[0]['name'], 'config': json.dumps(args[0])}
            self.data['notifications'].append(row); return {'id': 1}
        raise AssertionError(event)


class KumaTests(unittest.TestCase):
    def test_health_monitors_reject_tls_redirect_and_dns_conflicts(self):
        api = Kuma()
        catalog = m.health_catalog({'DOMAIN': 'lab.test', 'LAN_IP': '192.168.20.2'}, ['media'])
        self.assertNotIn('files-health', catalog)
        names = list(catalog)
        ids = m.health_apply(api, catalog, names, m.health_plan(api, catalog, names))
        self.assertEqual(len(ids), len(names))
        self.assertEqual(m.health_apply(api, catalog, names, m.health_plan(api, catalog, names)), ids)
        tls = next(row for row in api.data['monitors'].values() if row.get('url', '').startswith('https:'))
        for field, bad in (('ignoreTls', True), ('maxredirects', 5), ('accepted_statuscodes', ['200-399'])):
            old = tls[field]; tls[field] = bad
            before = len(api.calls)
            with self.assertRaises(h.SafetyError): m.health_plan(api, catalog, names)
            self.assertEqual(len(api.calls), before)
            tls[field] = old
        dns = next(row for row in api.data['monitors'].values() if row['type'] == 'dns')
        dns['dns_resolve_server'] = '8.8.8.8'
        with self.assertRaises(h.SafetyError): m.health_plan(api, catalog, names)

    def test_monitors_reconcile_without_duplicate_or_unrelated_edits(self):
        api = Kuma()
        ids = m.apply(api, ['radarr', 'sonarr'], m.plan(api, ['radarr', 'sonarr']))
        self.assertEqual(ids, [1, 2])
        count = len(api.calls)
        m.apply(api, ['radarr', 'sonarr'], m.plan(api, ['radarr', 'sonarr']))
        self.assertEqual(len(api.calls), count)
        api.data['monitors']['2']['hostname'] = 'external.example.test'
        with self.assertRaises(h.SafetyError): m.plan(api, ['radarr', 'sonarr'])

    def test_notification_only_changes_selected_monitors_and_preserves_existing_assignments(self):
        api = Kuma(); m.apply(api, ['radarr', 'sonarr'], m.plan(api, ['radarr', 'sonarr']))
        api.data['monitors']['1']['notificationIDList'] = {'99': True}
        unselected = deepcopy(api.data['monitors']['2'])
        desired = m.resend('sender@example.test', 'owner@example.test', 're_private-key')
        m.notification_apply(api, desired, [1], m.notification_plan(api, desired, [1]))
        self.assertEqual(api.data['monitors']['1']['notificationIDList'], {'99': True, '1': True})
        self.assertEqual(api.data['monitors']['2'], unselected)
        self.assertFalse(json.loads(api.data['notifications'][0]['config'])['applyExisting'])
        before = len([x for x in api.calls if x[0] in ('addNotification', 'editMonitor')])
        m.notification_apply(api, desired, [1], m.notification_plan(api, desired, [1]))
        self.assertEqual(before, len([x for x in api.calls if x[0] in ('addNotification', 'editMonitor')]))

    def test_failed_email_or_conflicting_inventory_prevents_writes(self):
        api = Kuma(); m.apply(api, ['radarr'], m.plan(api, ['radarr']))
        desired = m.resend('sender@example.test', 'owner@example.test', 're_private-key')
        review = m.notification_plan(api, desired, [1]); api.fail_test = True
        with self.assertRaises(h.SafetyError): m.notification_apply(api, desired, [1], review)
        self.assertFalse(api.data['notifications'])
        api.fail_test = False; api.data['monitors']['1']['name'] = 'Changed concurrently'
        with self.assertRaises(h.SafetyError): m.notification_apply(api, desired, [1], review)
        self.assertFalse(api.data['notifications'])

    def test_session_credentials_and_resend_payload_only_use_stdin(self):
        api = m.API({}, 'owner', 'private-password', '123456')
        response = json.dumps({'ok': True, 'token': 'private-jwt', 'result': {'monitors': {}, 'notifications': []}})
        with patch.object(h, 'compose', return_value=response) as compose:
            api.snapshot()
            self.assertNotIn('private-password', repr(compose.call_args.args))
            self.assertIn('private-password', compose.call_args.kwargs['stdin_text'])
            api.snapshot()
            self.assertNotIn('private-password', compose.call_args.kwargs['stdin_text'])
            self.assertIn('private-jwt', compose.call_args.kwargs['stdin_text'])
            self.assertIsNone(api.login)
