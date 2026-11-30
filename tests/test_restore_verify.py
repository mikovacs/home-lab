"""Restore drills cannot address production databases or bind staged host files."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import restore_verify as verify


class RestoreVerificationTests(unittest.TestCase):
    def test_sqlite_is_checked_on_copy_including_wal_without_touching_original(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp); database = root / 'app.db'
            connection = sqlite3.connect(database)
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE retained(value TEXT)')
            connection.execute("INSERT INTO retained VALUES ('original')")
            connection.commit()
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            self.assertEqual(verify.sqlite_check(root), 1)
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})
            connection.close()

    def test_production_paths_and_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve(); runtime = base / 'runtime'; target = runtime / 'restore/test'
            target.mkdir(parents=True)
            c = {'RUNTIME_ROOT': str(runtime)}
            self.assertEqual(verify.staged(c, str(target)), target)
            with self.assertRaises(h.SafetyError): verify.staged(c, str(base))
            (target / 'escape').symlink_to(base)
            with self.assertRaises(h.SafetyError): verify.staged(c, str(target))

    def test_yuvomi_only_refuses_linked_data_and_ignores_unrelated_source_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary).resolve()
            target = runtime / 'restore/snapshot'
            data = target / 'srv/apps/yuvomi-data'
            data.mkdir(parents=True)
            (target / 'stack-env').symlink_to('/outside')
            c = {'RUNTIME_ROOT': str(runtime), 'APPDATA_ROOT': '/srv/apps'}
            self.assertEqual(verify.staged(c, target, True), data)
            (data / '.secrets').symlink_to('/outside')
            with self.assertRaises(h.SafetyError): verify.staged(c, target, True)

    def test_unknown_nonempty_database_is_not_reported_healthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'corrupt.db').write_bytes(b'broken database')
            with self.assertRaises(h.SafetyError): verify.sqlite_check(Path(tmp))

    def test_sql_import_is_isolated_and_cleanup_targets_only_labelled_id(self):
        self.check_sql_import('authentik', 'identity')

    def check_sql_import(self, database, stack):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp); dump = root / ('srv/runtime/dumps/' + database + '.sql')
            dump.parent.mkdir(parents=True); dump.write_text('CREATE TABLE example (id integer);')
            calls = []; names = []
            def run(args, **kwargs):
                args = list(map(str, args)); calls.append(args)
                if args[:2] == ['docker', 'run']:
                    name = args[args.index('--name') + 1]; names.append(name)
                    self.assertIn('--read-only', args)
                    self.assertEqual(args[args.index('--network') + 1], 'none')
                    self.assertNotIn('-v', args); self.assertNotIn('--mount', args)
                    env = Path(args[args.index('--env-file') + 1])
                    self.assertEqual(env.stat().st_mode & 0o777, 0o600)
                    self.assertIn('--auth-host=scram-sha-256', env.read_text())
                    self.assertNotIn('POSTGRES_PASSWORD=', ' '.join(args))
                if 'information_schema.tables' in ' '.join(args): return '1\n'
                if 'PGPASSWORD=invalid-restore-test' in args:
                    raise subprocess.CalledProcessError(2, args)
                if args[:2] == ['docker', 'inspect']:
                    return json.dumps([{'Id': 'owned-test-id', 'Config': {'Labels': {'homelab.restore-test': names[0]}}}])
                return ''
            definition = json.dumps({'services': {'postgres': {'image': 'postgres:17.7-alpine3.23'}}})
            with patch.object(h, 'compose', return_value=definition) as compose, patch.object(h, 'run', side_effect=run):
                verify.postgres_check({'RUNTIME_ROOT': '/srv/runtime'}, root, database)
                self.assertEqual(compose.call_args.args[1], stack)
            self.assertEqual(calls[-1], ['docker', 'rm', '-f', 'owned-test-id'])
            self.assertEqual(dump.read_text(), 'CREATE TABLE example (id integer);')

    def test_cleanup_refuses_foreign_container_even_after_start_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); dump = root / 'srv/runtime/dumps/n8n.sql'
            dump.parent.mkdir(parents=True); dump.write_text('SELECT 1;')
            def run(args, **kwargs):
                if args[:2] == ['docker', 'run']: raise subprocess.CalledProcessError(1, args)
                if args[:2] == ['docker', 'inspect']: return '[{"Id":"foreign","Config":{"Labels":{}}}]'
                self.fail('Must not remove an unowned container')
            with patch.object(h, 'compose', return_value='{"services":{"postgres":{"image":"postgres:17.7-alpine3.23"}}}'), \
                 patch.object(h, 'run', side_effect=run), self.assertRaises(h.SafetyError):
                verify.postgres_check({'RUNTIME_ROOT': '/srv/runtime'}, root, 'n8n')
