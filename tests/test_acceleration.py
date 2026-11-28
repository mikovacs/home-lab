"""Acceleration is opt-in, identity-bound and retained by the boot controller."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import acceleration as m
import homelab as h


class AccelerationTests(unittest.TestCase):
    def test_default_does_not_probe_hardware_and_changed_identity_fails(self):
        with patch.object(m, 'inspect') as inspect:
            m.validate({}); inspect.assert_not_called()
            inspect.return_value = {'gid': '104', 'device': '/sys/devices/pci-fixture'}
            c = {'JELLYFIN_ACCELERATION': 'yes', 'DRI_PATH': '/dev/dri/renderD128', 'RENDER_GID': '104',
                 'JELLYFIN_DRI_DEVICE': '/sys/devices/pci-fixture'}
            m.validate(c)
            c['RENDER_GID'] = '105'
            with self.assertRaises(h.SafetyError): m.validate(c)

    def test_no_directory_or_unverified_node_is_accepted(self):
        for value in ('/dev/dri', '/dev/sda', '/tmp/renderD128', '/dev/dri/renderD128/../card0'):
            with self.assertRaises(h.SafetyError): m.inspect(value)

    def test_compose_retains_override_for_recreation_and_boot(self):
        c = h.config(example=True)
        with patch.object(h, 'run', return_value='') as run:
            h.compose(c, 'media', 'config')
            self.assertNotIn(h.ROOT / 'stacks/media/acceleration.yaml', run.call_args.args[0])
            c.update(JELLYFIN_ACCELERATION='yes', DRI_PATH='/dev/dri/renderD128', RENDER_GID='104')
            h.compose(c, 'media', 'up', '-d')
            self.assertIn(h.ROOT / 'stacks/media/acceleration.yaml', run.call_args.args[0])
            c['DRI_PATH'] = '/dev/dri'
            with self.assertRaises(h.SafetyError): h.compose(c, 'media', 'up', '-d')
