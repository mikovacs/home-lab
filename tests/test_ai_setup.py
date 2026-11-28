"""AI operations require opt-in and never replace existing owners."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import ai_setup as m
import homelab as h


class AISetupTests(unittest.TestCase):
    def test_owner_bootstrap_cleanup_and_retry(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(h, 'gates'), patch.object(h, 'compose') as compose:
            root = Path(temporary); (root / 'webui').mkdir()
            c = {'APPDATA_ROOT': temporary, 'SECRETS_ROOT': temporary}
            password = 'private-password$#literal'
            m.bootstrap(c, 'owner@example.test', password)
            path = root / 'webui-bootstrap.env'
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn(password, path.read_text()); self.assertNotIn(password, repr(compose.call_args))
            with self.assertRaises(h.SafetyError): m.cleanup(c)
            with sqlite3.connect(root / 'webui/webui.db') as database:
                database.execute('CREATE TABLE user (id TEXT)'); database.execute("INSERT INTO user VALUES ('owner')")
            with self.assertRaises(h.SafetyError): m.bootstrap(c, 'other@example.test', password)
            m.cleanup(c); self.assertFalse(path.exists())
            m.cleanup(c)
            self.assertNotIn('-f', compose.call_args.args)

    def test_unmanaged_bootstrap_file_and_symlink_preserved(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(h, 'gates'), patch.object(h, 'compose') as compose:
            root = Path(temporary); c = {'APPDATA_ROOT': temporary, 'SECRETS_ROOT': temporary}
            path = root / 'webui-bootstrap.env'; path.write_text('personal configuration')
            with self.assertRaises(h.SafetyError): m.bootstrap(c, 'owner@example.test', 'private-password')
            self.assertEqual(path.read_text(), 'personal configuration'); compose.assert_not_called()

    def test_model_download_is_explicit_and_gate_precedes_operations(self):
        with patch.object(h, 'gates') as gate, patch.object(h, 'compose') as compose:
            m.model({}, 'reviewed:tiny')
            self.assertFalse(any('pull' in call.args for call in compose.call_args_list))
            gate.assert_called_with({}, 'ai')
            compose.reset_mock(); m.model({}, 'reviewed:tiny', download=True)
            self.assertIn('pull', compose.call_args_list[0].args)
            with self.assertRaises(h.SafetyError): m.model({}, '--untrusted')
