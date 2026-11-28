"""Host-agent archive and service security tests without host changes."""
import hashlib
import io
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import beszel_agent as m
import homelab as h


class BeszelTests(unittest.TestCase):
    def archive(self, root, symlink=False):
        path = root / 'agent.tar.gz'
        binary = b'\x7fELF\x02\x01' + bytes(12) + struct.pack('<H', 62) + bytes(20)
        with tarfile.open(path, 'w:gz') as archive:
            member = tarfile.TarInfo('beszel-agent'); member.size = len(binary)
            if symlink: member.type = tarfile.SYMTYPE; member.linkname = '/etc/passwd'; member.size = 0
            archive.addfile(member, io.BytesIO(binary))
        return path, hashlib.sha256(path.read_bytes()).hexdigest(), binary

    def test_checksum_architecture_and_links_are_checked_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            path, digest, binary = self.archive(Path(temporary))
            self.assertEqual(m.archive_binary(path, digest, 'x86_64'), binary)
            with self.assertRaises(h.SafetyError): m.archive_binary(path, '0' * 64, 'x86_64')
            with self.assertRaises(h.SafetyError): m.archive_binary(path, digest, 'aarch64')
            path, digest, _ = self.archive(Path(temporary), symlink=True)
            with self.assertRaises(h.SafetyError): m.archive_binary(path, digest, 'x86_64')

    def test_unit_has_no_docker_authority_or_network_listener(self):
        unit = m.unit({'RUNTIME_ROOT': '/run/homelab', 'SECRETS_ROOT': '/etc/homelab/secrets'}, '/usr/local/bin/fixture')
        for required in ('User=homelab-beszel', 'Environment=NETWORK=unix', 'Environment=DOCKER_HOST=\n',
                         'LoadCredential=token:', 'RestrictAddressFamilies=AF_UNIX AF_NETLINK',
                         'InaccessiblePaths=-/run/docker.sock', 'CapabilityBoundingSet=\n'):
            self.assertIn(required, unit)
        self.assertNotIn('SupplementaryGroups=', unit)

    def test_conflicting_unit_prevents_user_creation_or_execution(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(h, 'root_only'), patch.object(h, 'run') as run:
            root = Path(temporary).resolve(); (root / 'beszel').mkdir()
            (root / 'homelab-beszel-agent.service').write_text('personal unit')
            c = {'RUNTIME_ROOT': str(root), 'SECRETS_ROOT': str(root)}
            with patch.object(m, 'archive_binary', return_value=b'fixture'):
                with self.assertRaises(h.SafetyError):
                    m.install(c, 'archive', 'checksum', 'ssh-ed25519 public', 'token', binary_root=root / 'bin', unit_root=root)
            run.assert_not_called()
            self.assertFalse((root / 'beszel/agent').exists())
