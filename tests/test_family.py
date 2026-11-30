"""Family Hub boundaries use temporary state and mocked host operations."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import installer
import kuma_setup
import onboarding
import onboarding_flow


class FamilyTests(unittest.TestCase):
    def test_optional_selection_manual_evidence_and_failed_health(self):
        self.assertIn('family', installer.APP_STACKS)
        self.assertNotIn('family', h.CORE)
        self.assertEqual(onboarding.selected(['family']), ['pinn'])
        self.assertNotIn('pinn', onboarding.selected(['media']))
        state = {}
        onboarding.record(state, 'pinn', 'started')
        self.assertFalse(onboarding.ok(state, 'pinn', 'verified'))
        self.assertFalse(onboarding.ok(state, 'pinn', 'confirmed'))
        onboarding.record(state, 'pinn', 'confirmed')
        onboarding.record(state, 'pinn', 'started', False)
        self.assertFalse(onboarding.ok(state, 'pinn', 'confirmed'))
        with self.assertRaises(h.SafetyError): onboarding.probe({}, 'pinn')
        rows = onboarding_flow.steps(['family'])
        self.assertEqual(rows[0][0], 'pinn-owner')
        self.assertIn('family.lab.test', onboarding_flow.instructions('family', {'DOMAIN': 'lab.test'}))
        self.assertNotIn('pinn', installer.REMOTE)
        self.assertEqual(installer.REMOTE['family'], 'family')

    def test_private_route_dashboard_and_monitor_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = h.config(example=True)
            c.update(RUNTIME_ROOT=tmp, SECRETS_ROOT=tmp, DOMAIN='lab.test', LAN_IP='10.2.3.4',
                     LAN_CIDR='10.2.3.0/24', ADMIN_CIDRS='100.64.0.0/10', REMOTE_APPS='')
            for name in ('traefik', 'homepage'):
                (Path(tmp) / name).mkdir()
            with patch.object(h, 'render_dockge_stacks'), patch.object(h.os, 'geteuid', return_value=1000):
                h.render(c)
            routes = json.loads((Path(tmp) / 'traefik/dynamic.yml').read_text())['http']
            self.assertEqual(routes['middlewares']['family-private']['ipAllowList']['sourceRange'],
                             ['10.2.3.0/24', '100.64.0.0/10'])
            self.assertNotIn('remote-family', routes['routers'])
            self.assertIn('Pinn', (Path(tmp) / 'homepage/services.yaml').read_text())
            self.assertNotIn('family-health', kuma_setup.health_catalog(c, ['media']))
            self.assertEqual(kuma_setup.health_catalog(c, ['family'])['family-health']['url'],
                             'http://family:3000/api/health')
            c.update(REMOTE_APPS='family', REMOTE_READY='yes', IDENTITY_READY='yes')
            with self.assertRaises(h.SafetyError): h.render(c)
            c['REMOTE_APPS'] = 'pinn'
            with self.assertRaises(h.SafetyError): h.render(c)
            c['REMOTE_APPS'] = 'auth,family'
            with patch.object(h, 'render_dockge_stacks'), patch.object(h.os, 'geteuid', return_value=1000):
                h.render(c)
            services = json.loads((Path(tmp) / 'traefik/dynamic.yml').read_text())['http']['services']
            self.assertFalse(services['remote-family']['loadBalancer']['passHostHeader'])
