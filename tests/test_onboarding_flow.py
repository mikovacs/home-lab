"""Fresh and interrupted guided onboarding never invents application acceptance."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import installer as ui
import onboarding_flow as f
import homelab as h


class FlowTests(unittest.TestCase):
    def test_all_tasks_have_procedures_and_optional_services_stay_opt_in(self):
        self.assertFalse(any(x[0] == 'ai' for x in f.steps(['media'])))
        self.assertFalse(any(x[0] == 'bazarr' for x in f.steps(['media'])))
        self.assertFalse(any(x[0] == 'private-admin' for x in f.steps(['management'])))
        self.assertTrue(any(x[0] == 'private-admin' for x in f.steps(['management'], 'admin')))
        for row in f.steps(list(f.TASKS), 'bazarr,admin'):
            text = f.instructions(row[4], {'DOMAIN': 'lab.test'})
            self.assertIn('1.', text)
            self.assertNotIn('DOMAIN', text)
            if row[2]: self.assertTrue(callable(getattr(ui.Wizard, row[2])))

    def test_crash_persists_pending_cursor_and_new_wizard_reconciles(self):
        step = ('paths', 'Paths', 'media_setup', 'paths', 'media')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = ui.Wizard(Path(tmp)); wizard.state.update(completed=['applications'], selected=['media']); wizard.save()
            with patch.object(f, 'steps', return_value=[step]), patch.object(wizard, 'c', return_value={}), \
                 patch.object(ui, 'prompt', return_value='run'), patch.object(wizard, 'media_setup', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt): wizard.workflow()
            resumed = ui.Wizard(Path(tmp))
            self.assertNotIn('paths', resumed.state['flow']['done'])
            def reconcile(mode):
                self.assertEqual(mode, 'paths'); resumed.mark('media-paths-verified')
            with patch.object(f, 'steps', return_value=[step]), patch.object(resumed, 'c', return_value={}), \
                 patch.object(ui, 'prompt', side_effect=['run', 'next']), patch.object(resumed, 'media_setup', side_effect=reconcile):
                resumed.workflow()
            state = ui.Wizard(Path(tmp)).state
            self.assertIn('paths', state['flow']['done'])
            self.assertNotIn('apps', state)

    def test_cancelled_adapter_cannot_advance_and_manual_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = ui.Wizard(Path(tmp)); wizard.state.update(completed=['applications'], selected=['media'])
            with patch.object(f, 'steps', return_value=[('paths','Paths','media_setup','paths','media')]), \
                 patch.object(wizard, 'c', return_value={}), patch.object(ui, 'prompt', side_effect=['run','next']), \
                 patch.object(wizard, 'media_setup', return_value=None):
                with self.assertRaises(h.SafetyError): wizard.workflow()
            with patch.object(f, 'steps', return_value=[('manual','Manual',None,None,'identity')]), \
                 patch.object(wizard, 'c', return_value={}), patch.object(ui, 'prompt', side_effect=['next',ui.Back()]), \
                 patch.object(ui, 'yes', return_value=False):
                with self.assertRaises(ui.Back): wizard.workflow()
            self.assertNotIn('manual', wizard.state['flow']['done'])
