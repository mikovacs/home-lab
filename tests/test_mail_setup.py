"""Private SMTP persistence and payload validation without sending email."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import mail_setup as m
import kuma_setup


class MailTests(unittest.TestCase):
    def test_private_idempotent_configuration_and_no_silent_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); root.chmod(0o700)
            c = {'SECRETS_ROOT': str(root)}
            args = ('owner@icloud.com', 'homelab@example.test', 'abcd-efgh-ijkl-mnop')
            m.save(c, *args); m.save(c, *args)
            path = root / 'authentik-email.env'
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn('AUTHENTIK_EMAIL__USE_TLS=true', path.read_text())
            with self.assertRaises(h.SafetyError): m.save(c, args[0], 'other@example.test', args[2])
            with self.assertRaises(h.SafetyError): m.settings(args[0], 'a@example.test\nINJECT=yes', args[2])

    def test_reject_symlinks_and_public_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); root.chmod(0o700)
            c = {'SECRETS_ROOT': str(root)}
            args = ('owner@icloud.com', 'homelab@example.test', 'abcd-efgh-ijkl-mnop')
            (root / 'authentik-email.env').symlink_to(root / 'other')
            with self.assertRaises(h.SafetyError): m.save(c, *args)
            (root / 'authentik-email.env').unlink(); root.chmod(0o755)
            with self.assertRaises(h.SafetyError): m.save(c, *args)

    def test_kuma_smtp_payload(self):
        value = kuma_setup.icloud('homelab@example.test', 'owner@example.test', 'owner@icloud.com', 'abcd-efgh-ijkl-mnop')
        self.assertEqual((value['type'], value['smtpHost'], value['smtpPort']), ('smtp', 'smtp.mail.me.com', 587))
        self.assertFalse(value['smtpIgnoreTLSError']); self.assertFalse(value['applyExisting'])
        self.assertFalse(value['smtpSecure'])
