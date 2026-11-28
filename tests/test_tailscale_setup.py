"""Only the server LAN /32 can be advertised; no provider calls in tests."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import tailscale_setup as m
import homelab as h


class TailscaleTests(unittest.TestCase):
    c = {'LAN_IP': '192.168.20.2', 'LAN_CIDR': '192.168.20.0/24'}
    devices = ['100.70.0.4/32']
    def test_first_apply_and_idempotent_retry_preserve_narrow_route(self):
        before = {'AdvertiseRoutes': [], 'NoSNAT': False, 'CorpDNS': True}
        desired = {'AdvertiseRoutes': ['192.168.20.2/32'], 'NoSNAT': True, 'CorpDNS': False}
        with tempfile.TemporaryDirectory() as temporary, patch.object(h, 'root_only'), patch.object(h, 'run') as run:
            path = Path(temporary) / 'forwarding.conf'
            with patch.object(m, 'inspect', return_value=before): review = m.plan(self.c, self.devices, path)
            with patch.object(m, 'inspect', side_effect=[before, desired]):
                admins = m.apply(self.c, self.devices, review, path)
            self.assertEqual(admins, '192.168.20.0/24,100.70.0.4/32')
            self.assertEqual(path.read_text(), m.FORWARDING)
            self.assertIn(['tailscale', 'set', '--advertise-routes=192.168.20.2/32', '--snat-subnet-routes=false', '--accept-dns=false'], [x.args[0] for x in run.call_args_list])
            run.reset_mock()
            with patch.object(m, 'inspect', return_value=desired):
                m.apply(self.c, self.devices, m.plan(self.c, self.devices, path), path)
            self.assertFalse(any(x.args[0][0] == 'tailscale' for x in run.call_args_list))

    def test_broad_routes_admin_ranges_and_unmanaged_files_refused(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(m, 'inspect') as inspect:
            path = Path(temporary) / 'forwarding.conf'
            inspect.return_value = {'AdvertiseRoutes': ['192.168.20.0/24'], 'NoSNAT': False, 'CorpDNS': True}
            with self.assertRaises(h.SafetyError): m.plan(self.c, self.devices, path)
            for devices in (['100.64.0.0/10'], ['192.168.20.5/32'], self.devices * 2):
                with self.assertRaises(h.SafetyError): m.plan(self.c, devices, path)
            inspect.return_value['AdvertiseRoutes'] = []
            path.write_text('personal forwarding configuration')
            with self.assertRaises(h.SafetyError): m.plan(self.c, self.devices, path)
            self.assertEqual(path.read_text(), 'personal forwarding configuration')
