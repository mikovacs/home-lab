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
import tribu_entrypoint


class FamilyTests(unittest.TestCase):
    def test_file_secrets_are_stable_and_invalid_values_never_become_shell_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in h.STACK_SECRETS['family']:
                h.atomic(root / name, 'a' * 64 + '\n', 0o600)
            first = tribu_entrypoint.environment(root)
            self.assertEqual(first, tribu_entrypoint.environment(root))
            self.assertEqual(first['JWT_SECRET'], 'a' * 64)
            for invalid in ('', 'short', '$(touch /tmp/not-executed)', 'a' * 65):
                (root / 'tribu-jwt-secret').write_text(invalid)
                with self.assertRaises(ValueError): tribu_entrypoint.environment(root)
                self.assertEqual((root / 'tribu-jwt-secret').read_text(), invalid)
            (root / 'tribu-jwt-secret').unlink()
            (root / 'tribu-jwt-secret').symlink_to(root / 'tribu-db-password')
            with self.assertRaises(ValueError): tribu_entrypoint.environment(root)

    def test_optional_selection_manual_evidence_and_failed_health(self):
        self.assertIn('family', installer.APP_STACKS)
        self.assertNotIn('family', h.CORE)
        self.assertEqual(onboarding.selected(['family']), ['tribu'])
        self.assertNotIn('tribu', onboarding.selected(['media']))
        state = {}
        onboarding.record(state, 'tribu', 'started')
        self.assertFalse(onboarding.ok(state, 'tribu', 'verified'))
        self.assertFalse(onboarding.ok(state, 'tribu', 'confirmed'))
        onboarding.record(state, 'tribu', 'confirmed')
        onboarding.record(state, 'tribu', 'started', False)
        self.assertFalse(onboarding.ok(state, 'tribu', 'confirmed'))
        with self.assertRaises(h.SafetyError): onboarding.probe({}, 'tribu')
        rows = onboarding_flow.steps(['family'])
        self.assertEqual(rows[0][0], 'family-owner')
        self.assertIn('family.lab.test', onboarding_flow.instructions('family', {'DOMAIN': 'lab.test'}))
        self.assertEqual(installer.REMOTE['family'], 'family')
        self.assertEqual(installer.selected_apps('auth,family'), ['auth', 'family'])
        with self.assertRaises(h.SafetyError): installer.selected_apps('family')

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
            self.assertIn('Family Hub', (Path(tmp) / 'homepage/services.yaml').read_text())
            self.assertNotIn('family-health', kuma_setup.health_catalog(c, ['media']))
            self.assertEqual(kuma_setup.health_catalog(c, ['family'])['family-health']['url'],
                             'http://family:3000/api/health')
            c.update(REMOTE_APPS='family', REMOTE_READY='yes', IDENTITY_READY='yes')
            with self.assertRaises(h.SafetyError): h.render(c)
            c['REMOTE_APPS'] = 'auth,family'
            with patch.object(h, 'render_dockge_stacks'), patch.object(h.os, 'geteuid', return_value=1000):
                h.render(c)
            routes = json.loads((Path(tmp) / 'traefik/dynamic.yml').read_text())['http']
            route = routes['routers']['remote-family']
            self.assertEqual(route['entryPoints'], ['tunnel'])
            self.assertEqual(route['middlewares'], ['headers@file'])
            self.assertEqual(route['rule'], 'Host(`family.lab.test`)')

    def test_tunnel_refuses_family_before_native_sso_setup(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(tmp))
            wizard.state.update(selected=['family'], completed=['identity', 'tunnel-credentials'])
            onboarding.record(wizard.state, 'tribu', 'confirmed')
            with patch.object(wizard, 'c', return_value=h.config(example=True)), \
                 patch.object(installer, 'prompt', return_value='auth,family'), \
                 patch.object(installer, 'ensure_dns') as dns, patch.object(h, 'compose') as compose:
                with self.assertRaisesRegex(h.SafetyError, 'Complete Family Hub native OIDC'):
                    wizard.remote()
            dns.assert_not_called(); compose.assert_not_called()

    def test_backup_quiesces_family_and_restores_exact_running_set(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp).resolve()
            c = h.config(example=True)
            for key in ('APPDATA_ROOT', 'SECRETS_ROOT', 'RUNTIME_ROOT', 'DATA_ROOT', 'HOMELAB_CONFIG_DIR'):
                c[key] = str(root / key.lower())
            secret = Path(c['SECRETS_ROOT']); secret.mkdir(mode=0o700)
            h.atomic(secret / 'restic-password', 'test-only', 0o600)
            dumps = Path(c['RUNTIME_ROOT']) / 'dumps'; dumps.mkdir(parents=True)
            c['RESTIC_REPOSITORY'] = c['DATA_ROOT'] + '/backups/restic'
            calls = []
            def compose(config, stack, *args, **kwargs):
                calls.append((stack, args))
                if args[0] == 'ps': return 'postgres\nbackend\nvalkey\nfamily\n' if stack == 'family' else ''
                return ''
            def dump(command, **kwargs):
                self.assertEqual(calls[-1], ('family', ('stop', 'backend', 'valkey', 'family')))
                self.assertEqual(command[-1], 'tribu')
                kwargs['stdout'].write('-- test household\n')
            with patch.object(h, 'root_only'), patch.object(h, 'mounted'), \
                 patch.object(h, 'compose', side_effect=compose), patch.object(h, 'run', return_value=''), \
                 patch.object(h.subprocess, 'run', side_effect=dump):
                h.backup(c)
            self.assertEqual(json.loads((dumps / 'manifest.json').read_text())['fresh_logical_dumps'], ['tribu'])
            self.assertIn(('family', ('stop', 'postgres')), calls)
            self.assertEqual(calls[-1][1][-4:], ('postgres', 'backend', 'valkey', 'family'))
            self.assertEqual((dumps / 'tribu.sql').stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
