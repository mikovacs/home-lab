"""Evidence must survive interruption without promoting container status to acceptance."""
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
import onboarding as o
import radarr_proxy as proxy


class EvidenceTests(unittest.TestCase):
    def test_native_probes_require_authenticated_application_data(self):
        import media_setup
        with patch.object(media_setup, 'LocalAPI') as factory:
            api = factory.return_value
            for app, response in (('jellyfin', {'Version': '12.4'}),
                                  ('bazarr', {'data': {'bazarr_version': '1.6.2'}})):
                api.request.return_value = response
                self.assertTrue(o.probe({}, app, token='private-token'))
                api.request.return_value = {}
                with self.assertRaises(h.SafetyError): o.probe({}, app, token='private-token')
            api.request.return_value = {}
            self.assertTrue(o.probe({}, 'qbittorrent', username='owner', password='private-password'))
            api.logout.assert_called_once()
            with self.assertRaises(h.SafetyError): o.probe({}, 'qbittorrent')
        with self.assertRaises(h.SafetyError): o.probe({}, 'n8n')

    def test_bootstrap_inventory_lists_names_without_reading_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('webui-bootstrap.env', 'files-bootstrap.verified', 'owner.pending', 'unrelated.key'):
                (root / name).write_text('NEVER-PRINT-THIS')
            with patch.object(Path, 'read_text', side_effect=AssertionError('Must not read credentials')):
                names = o.pending_bootstrap({'SECRETS_ROOT': tmp})
            self.assertEqual(names, ['files-bootstrap.verified', 'owner.pending', 'webui-bootstrap.env'])
            self.assertNotIn('NEVER-PRINT-THIS', repr(names))

    def test_failed_probe_revokes_acceptance_but_preserves_configuration(self):
        state = {}
        for field in ('configured', 'started', 'verified', 'confirmed'): o.record(state, 'radarr', field)
        o.record(state, 'radarr', 'verified', False)
        self.assertTrue(o.ok(state, 'radarr', 'configured'))
        self.assertFalse(o.ok(state, 'radarr', 'verified'))
        self.assertFalse(o.ok(state, 'radarr', 'confirmed'))

    def test_legacy_stack_acceptance_never_implies_application_evidence(self):
        self.assertFalse(o.ok({'native_stacks': ['media']}, 'radarr', 'confirmed'))
        self.assertNotIn('bazarr', o.selected(['media']))
        self.assertNotIn('open-webui', o.selected(['media'], 'bazarr,admin'))
        self.assertIn('bazarr', o.selected(['media'], 'bazarr'))

    def test_adopt_configuration_resume_and_private_state_without_deploy(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(tmp))
            wizard.environment.write_text('')
            wizard.state.update(completed=['identity'], selected=['media'])
            with patch.object(wizard, 'c', return_value={'SECRETS_ROOT': tmp}), patch.object(installer, 'prompt', side_effect=['radarr', 'configured']), \
                 patch.object(installer, 'yes', return_value=True), patch.object(h, 'compose') as compose:
                wizard.onboarding()
                compose.assert_not_called()
            again = installer.Wizard(Path(tmp))
            self.assertTrue(o.ok(again.state, 'radarr', 'configured'))
            self.assertFalse(o.ok(again.state, 'radarr', 'verified'))
            self.assertEqual(wizard.file.stat().st_mode & 0o777, 0o600)

    def test_api_key_is_only_in_stdin_and_redirects_are_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'radarr'; folder.mkdir()
            key = 'a' * 32
            (folder / 'config.xml').write_text('<Config><ApiKey>' + key + '</ApiKey></Config>')
            with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\n\n{"version":"7.0.3"}') as compose:
                self.assertTrue(o.probe({'APPDATA_ROOT': tmp}, 'radarr'))
            self.assertNotIn(key, repr(compose.call_args.args))
            self.assertIn(key, compose.call_args.kwargs['stdin_text'])
            self.assertNotIn('--location', compose.call_args.args)
            with patch.object(h, 'compose', return_value='<html>Login</html>'):
                with self.assertRaises(h.SafetyError): o.probe({'APPDATA_ROOT': tmp}, 'radarr')

    def test_symlink_state_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); (base / 'other').write_text('{}')
            (base / 'wizard.json').symlink_to(base / 'other')
            with self.assertRaises(h.SafetyError): installer.Wizard(base)

    def test_mutation_invalidation_is_persisted_before_an_api_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
            wizard = installer.Wizard(Path(tmp))
            for field in ('configured', 'started', 'verified', 'confirmed'): o.record(wizard.state, 'open-webui', field)
            wizard.save()
            wizard.invalidate('open-webui')
            resumed = installer.Wizard(Path(tmp))
            self.assertFalse(o.ok(resumed.state, 'open-webui', 'confirmed'))
            self.assertFalse(o.ok(resumed.state, 'open-webui', 'verified'))
            self.assertTrue(o.ok(resumed.state, 'open-webui', 'started'))


class ProxyTests(unittest.TestCase):
    def test_restored_oidc_without_external_pin_blocks_every_start_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'radarr'; folder.mkdir()
            (folder / 'config.xml').write_text('<Config><AuthenticationMethod>Oidc</AuthenticationMethod>'
                                              '<TrustedNetworks>172.20.0.9/32</TrustedNetworks></Config>')
            c = h.config(example=True); c.update(APPDATA_ROOT=tmp, TRAEFIK_PROXY_IP='')
            with patch.object(h, 'run') as run:
                for stack in ('infrastructure', 'media'):
                    for action in ('up', 'create', 'start', 'restart'):
                        with self.subTest(stack=stack, action=action), self.assertRaises(h.SafetyError):
                            h.compose(c, stack, action, dry=True)
                run.assert_not_called()
                h.compose(c, 'media', 'stop')  # Recovery must remain available.
                run.assert_called_once()
            c['TRAEFIK_PROXY_IP'] = '172.20.0.3'
            with patch.object(h, 'run') as run:
                for stack, override in (('infrastructure', 'proxy-address.yaml'), ('media', 'proxy-trust.yaml')):
                    h.compose(c, stack, 'up', '-d', '--force-recreate')
                    self.assertIn(h.ROOT / 'stacks' / stack / override, run.call_args.args[0])
                    self.assertEqual(run.call_args.kwargs['env']['TRAEFIK_PROXY_IP'], '172.20.0.3')

    def test_fresh_bootstrap_and_native_forms_do_not_require_oidc_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = {'APPDATA_ROOT': tmp}
            proxy.require_persistent_trust(c)
            folder = Path(tmp) / 'radarr'; folder.mkdir()
            file = folder / 'config.xml'
            file.write_text('<Config><AuthenticationMethod>Forms</AuthenticationMethod></Config>')
            proxy.require_persistent_trust(c)
            file.write_text('broken XML')
            with self.assertRaises(h.SafetyError): proxy.require_persistent_trust(c)

    def review(self, tmp, trust='', extra=None, configured='', env=None):
        path = Path(tmp) / 'radarr'; path.mkdir(exist_ok=True)
        (path / 'config.xml').write_text('<Config><TrustedNetworks>' + trust + '</TrustedNetworks><OidcClientSecret>DO-NOT-PRINT</OidcClientSecret></Config>')
        container = {'Id': 'one', 'Config': {'Labels': {'com.docker.compose.project': 'homelab-infrastructure',
                     'com.docker.compose.service': 'traefik'}}, 'NetworkSettings': {'Networks': {'proxy': {'IPAddress': '172.20.0.2'}}}}
        network = {'Driver': 'bridge', 'IPAM': {'Config': [{'Subnet': '172.20.0.0/24'}]},
                   'Containers': extra or {'one': {'IPv4Address': '172.20.0.2/24'}}}
        radarr = {'Config': {'Labels': {'com.docker.compose.project': 'homelab-media',
                  'com.docker.compose.service': 'radarr'}, 'Env': env or []}}
        with patch.object(h, 'compose', return_value='one'), patch.object(h, 'run', side_effect=[json.dumps([container]), json.dumps([network]), json.dumps([radarr])]):
            return proxy.inspect({'APPDATA_ROOT': tmp, 'PROXY_NETWORK': 'proxy', 'TRAEFIK_PROXY_IP': configured})

    def test_review_is_repeatable_and_never_returns_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self.review(tmp)
            self.assertEqual(first, self.review(tmp))
            self.assertNotIn('DO-NOT-PRINT', repr(first))
            self.assertEqual(self.review(tmp, '172.20.0.2/32', configured='172.20.0.2')['address'], '172.20.0.2')

    def test_conflicts_and_changed_proxy_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kwargs in ({'trust': '172.20.0.0/24'}, {'configured': '172.20.0.3'},
                           {'extra': {'other': {'IPv4Address': '172.20.0.2/24'}}}):
                with self.subTest(kwargs=kwargs), self.assertRaises(h.SafetyError): self.review(tmp, **kwargs)

    def test_effective_environment_is_checked_without_returning_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(h.SafetyError):
                self.review(tmp, env=['RADARR__SERVER__TRUSTEDNETWORKS=0.0.0.0/0'])
            result = self.review(tmp, env=['RADARR__AUTH__OIDCCLIENTID=effective-client',
                                          'RADARR__AUTH__OIDCCLIENTSECRET=never-return'])
            self.assertEqual(result['client_id'], 'effective-client')
            self.assertNotIn('never-return', repr(result))

    def test_only_host_addresses_and_managed_overrides(self):
        for value in ('0.0.0.0', '::1', '172.20.0.0/24', '127.0.0.1', '8.8.8.8'):
            with self.subTest(value=value), self.assertRaises(h.SafetyError): proxy.address(value)
        c = h.config(example=True); c['TRAEFIK_PROXY_IP'] = '172.20.0.2'
        with patch.object(h, 'run') as run:
            for stack, file in (('media', 'proxy-trust.yaml'), ('infrastructure', 'proxy-address.yaml')):
                h.compose(c, stack, 'config')
                self.assertIn(h.ROOT / 'stacks' / stack / file, run.call_args.args[0])
