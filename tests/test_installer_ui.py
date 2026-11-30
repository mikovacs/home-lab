import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import installer_ui
import installer
import tempfile
import json


class InstallerUITests(unittest.TestCase):
    def test_plain_menu_counts_only_installation_stages(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.dict(os.environ, {'NO_COLOR': '1'}):
            installer_ui.menu([('setup', 'Prepare host', None), ('apps', 'Applications', None)],
                              ['setup', 'guide:01'])
        text = output.getvalue()
        self.assertIn('1/2 stages recorded', text)
        self.assertIn('DONE  Prepare host', text)
        self.assertIn('NEXT  Applications', text)
        self.assertNotIn('\033', text)

    def test_narrow_terminal_wraps_menu_and_preview_needs_no_host(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.dict(os.environ, {'NO_COLOR': '1'}), \
             patch.object(installer_ui.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 24))):
            installer_ui.menu(installer.STAGES, [])
        self.assertTrue(all(len(line) <= 40 for line in output.getvalue().splitlines()))
        with patch.object(sys, 'argv', ['installer', '--preview']), patch.object(installer.h, 'root_only') as root, \
             patch.object(installer.h, 'config') as config, contextlib.redirect_stdout(io.StringIO()):
            installer.main()
        root.assert_not_called(); config.assert_not_called()

    def test_back_at_menu_and_interrupted_step_preserve_state(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(directory))
            wizard.mark('settings')
            with patch.object(installer, 'prompt', side_effect=[installer.Back(), '2', '0']), \
                 patch.object(wizard, 'bootstrap', side_effect=KeyboardInterrupt):
                wizard.menu()
            self.assertEqual(installer.Wizard(Path(directory)).state['completed'], ['settings'])

    def test_first_install_resumes_without_repeating_or_advancing_past_decline(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(directory))
            wizard.mark('settings')
            with patch.object(installer, 'yes', return_value=True), patch.object(wizard, 'settings') as settings, \
                 patch.object(wizard, 'bootstrap') as bootstrap, patch.object(wizard, 'storage') as storage:
                wizard.first_install()
                settings.assert_not_called()
                bootstrap.assert_called_once()
                storage.assert_not_called()

    def test_first_install_offers_onboarding_before_tunnel(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(directory))
            wizard.state['completed'] = [row[0] for row in installer.STAGES[:8]]
            with patch.object(installer, 'yes', side_effect=[True, False]), patch.object(wizard, 'workflow') as flow, \
                 patch.object(wizard, 'tunnel_credentials') as tunnel:
                wizard.first_install()
                flow.assert_called_once()
                tunnel.assert_not_called()

    def test_tools_help_dispatch_and_cancel_preserve_resume_state(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            wizard = installer.Wizard(Path(directory))
            wizard.mark('settings')
            with patch.object(installer, 'prompt', side_effect=['?', 'm', '?', installer.Back(), '0']), \
                 patch.object(wizard, 'media_setup') as media:
                wizard.menu()
            media.assert_called_once()
            self.assertEqual(installer.Wizard(Path(directory)).state['completed'], ['settings'])

    def test_tools_explain_prerequisites_without_ansi_on_plain_output(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(installer_ui.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 24))):
            installer_ui.tools()
        self.assertIn('media running', output.getvalue())
        self.assertIn('server enrolled', ' '.join(output.getvalue().split()))
        self.assertTrue(all(len(line) <= 40 for line in output.getvalue().splitlines()))

    def test_guide_records_only_confirmed_sections(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ):
            wizard = installer.Wizard(Path(directory))
            with patch.object(installer, 'yes', side_effect=[True, False]), contextlib.redirect_stdout(io.StringIO()):
                wizard.guide()
            state = json.loads(wizard.file.read_text())
            self.assertEqual(state['completed'], ['guide:01'])
            self.assertNotIn('native-accounts', state['completed'])



if __name__ == '__main__':
    unittest.main()
