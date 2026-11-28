"""An exact hotfix can migrate; unrelated changes must remain protected."""
import json
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import releases as r
import migrate_radarr_proxy as migration


class MigrationTests(unittest.TestCase):
    def fixture(self, directory):
        base = Path(directory).resolve(); target = base / 'source'; state_dir = base / 'host'
        target.mkdir(); state_dir.mkdir(mode=0o700)
        for stack in ('infrastructure', 'media'):
            folder = target / 'stacks' / stack; folder.mkdir(parents=True)
            (folder / 'compose.yaml').write_text('original ' + stack + '\n')
        state = {'schema': 2, 'target': str(target), 'repository': 'example/lab',
                 'release': 'v1.0.13', 'archive_sha256': 'a' * 64, 'files': r.source_manifest(target, state_dir)}
        for stack, line in (('infrastructure', '        ipv4_address: 172.18.0.3\n'),
                            ('media', '      RADARR__SERVER__TRUSTEDNETWORKS: 172.18.0.3/32\n')):
            path = target / 'stacks' / stack / 'compose.yaml'; path.write_text(path.read_text() + line)
        (state_dir / 'host.env').write_text('TRAEFIK_PROXY_IP=172.18.0.3\n')
        r.write_json(state_dir / 'radarr-proxy-migration.json', r.proxy_migration_receipt(state, '172.18.0.3'))
        return target, state_dir, state

    def test_repeated_validation_preserves_hotfix_and_original_release_record(self):
        with tempfile.TemporaryDirectory() as directory:
            target, host, state = self.fixture(directory)
            original = json.dumps(state); before = r.source_manifest(target, host)
            for _ in range(2): r.clean_source(target, 'example/lab', host, state)
            self.assertEqual(r.source_manifest(target, host), before)
            self.assertEqual(json.dumps(state), original)
            self.assertEqual((host / 'radarr-proxy-migration.json').stat().st_mode & 0o777, 0o600)

    def test_unrelated_edits_permissions_and_missing_pin_are_rejected(self):
        for change in ('extra', 'content', 'mode', 'pin', 'receipt'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                target, host, state = self.fixture(directory)
                source = target / 'stacks/media/compose.yaml'
                if change == 'extra': (target / 'keep-me').write_text('operator data')
                if change == 'content': source.write_text(source.read_text() + '# retain my change\n')
                if change == 'mode': source.chmod(0o600)
                if change == 'pin': (host / 'host.env').write_text('TRAEFIK_PROXY_IP=172.18.0.4\n')
                if change == 'receipt': state['archive_sha256'] = 'b' * 64
                with self.assertRaises(r.InstallError): r.clean_source(target, 'example/lab', host, state)

    def test_old_target_cannot_drop_hotfix_before_managed_support_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(r.InstallError): r.require_proxy_migration_target(Path(directory))
        r.require_proxy_migration_target(Path(__file__).resolve().parents[1])

    def test_prepare_preserves_cache_and_hotfix_and_resumes_after_saved_pin(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            target, host, state = self.fixture(directory)
            (host / 'radarr-proxy-migration.json').unlink()
            r.write_json(host / 'release.json', state)
            runtime = host / 'runtime'; runtime.mkdir()
            secrets = host / 'secrets'; secrets.mkdir(mode=0o700)
            config = host / 'host.env'
            config.write_text(f'RUNTIME_ROOT={runtime}\nSECRETS_ROOT={secrets}\nPROXY_NETWORK=proxy\n')
            config.chmod(0o600)
            cache = target / 'scripts/lib/__pycache__/homelab.cpython-313.pyc'
            cache.parent.mkdir(parents=True); cache.write_bytes(b'preserve cache fixture')
            native = [{'NetworkSettings': {'Networks': {'proxy': {'IPAddress': '172.18.0.3',
                        'IPAMConfig': {'IPv4Address': '172.18.0.3'}}}}},
                      {'Config': {'Env': ['RADARR__SERVER__TRUSTEDNETWORKS=172.18.0.3/32']}}]
            argv = ['migrate', '--state-dir', str(host), '--address', '172.18.0.3', '--apply']
            real_write = r.write_json
            with patch.object(sys, 'argv', argv), patch.object(migration.os, 'geteuid', return_value=0), \
                 patch.object(r, 'installation_lock', return_value=contextlib.nullcontext()), \
                 patch.object(migration.subprocess, 'run', return_value=type('Result', (), {'returncode': 0, 'stdout': json.dumps(native)})()):
                with patch.object(r, 'write_json', side_effect=OSError('interrupted receipt write')):
                    with self.assertRaises(OSError): migration.main()
                self.assertFalse(cache.exists())
                self.assertEqual(next(secrets.glob('proxy-migration-*/*.pyc')).read_bytes(), b'preserve cache fixture')
                self.assertIn('TRAEFIK_PROXY_IP=172.18.0.3', config.read_text())
                migration.main()
                migration.main()
            self.assertEqual(json.loads((host / 'release.json').read_text()), state)
            r.clean_source(target, 'example/lab', host, state)
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
