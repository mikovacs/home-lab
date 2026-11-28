"""Kill the installer process after each persisted media write, then start a new one.

All API boundaries use private file-backed fixtures. No Docker/provider/host calls.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/lib'))
import homelab as h
import installer
import media_setup
import media_integrations
import onboarding
from test_media_setup import FakeAPI
from test_media_integrations import API


def worker(base, fail_after):
    (base / 'wizard').mkdir(mode=0o700, exist_ok=True)
    saved = base / 'native.json'
    state = json.loads(saved.read_text()) if saved.exists() else {}
    qbit = FakeAPI('qbittorrent'); roots = {app: FakeAPI(app) for app in media_setup.ROOTS}
    arrs = {app: API(app) for app in media_setup.ROOTS}; prowlarr = API('prowlarr')
    clients = {'qbit': qbit, **{app + '-root': api for app, api in roots.items()}, **arrs, 'prowlarr': prowlarr}
    for key, api in clients.items():
        if key in state:
            if isinstance(api, FakeAPI): api.data = state[key]
            else: api.rows = state[key]
    count = state.get('writes', 0)
    def instrument(api):
        original = api.request
        def request(method, path, *args, **kwargs):
            nonlocal count
            result = original(method, path, *args, **kwargs)
            if method != 'GET' and not path.endswith('/test'):
                count += 1
                snapshot = {key: (value.data if isinstance(value, FakeAPI) else value.rows) for key, value in clients.items()}
                snapshot['writes'] = count
                h.atomic(saved, json.dumps(snapshot), 0o600)
                if count == fail_after: os._exit(75)  # Deliberately skip finally/atexit/state saves.
            return result
        api.request = request
    for api in clients.values(): instrument(api)
    with patch.object(h, 'root_only'):
        wizard = installer.Wizard(base / 'wizard')
    wizard.state['selected'] = ['media']
    for name in ('qbittorrent', 'radarr', 'sonarr', 'prowlarr'):
        onboarding.record(wizard.state, name, 'configured', False)
    wizard.save()
    media_setup.apply(qbit, roots, media_setup.plan(qbit, roots))
    reviewed = media_integrations.plan(arrs, prowlarr, 'owner', 'test-only-password')
    media_integrations.apply(arrs, prowlarr, 'owner', 'test-only-password', reviewed)
    for name in ('qbittorrent', 'radarr', 'sonarr', 'prowlarr'):
        onboarding.record(wizard.state, name, 'configured')
    wizard.mark('media-connections-configured')


class ProcessResumeTests(unittest.TestCase):
    def test_fresh_and_each_lost_write_resume_in_new_process(self):
        for fail_after in range(9):
            with self.subTest(write=fail_after), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary).resolve()
                media = base / 'existing.mkv'; media.write_bytes(b'untouched existing media')
                link = base / 'torrent.mkv'; os.link(media, link)
                before = (media.stat().st_ino, media.stat().st_nlink, media.stat().st_mode, media.stat().st_mtime_ns)
                command = [sys.executable, '-B', __file__, '--worker', str(base)]
                first = subprocess.run(command + [str(fail_after)], capture_output=True, text=True)
                self.assertEqual(first.returncode, 75 if fail_after else 0, first.stderr)
                if fail_after:
                    pending = json.loads((base / 'wizard/wizard.json').read_text())
                    self.assertFalse(onboarding.ok(pending, 'radarr', 'configured'))
                for _ in range(2):
                    resumed = subprocess.run(command + ['0'], capture_output=True, text=True)
                    self.assertEqual(resumed.returncode, 0, resumed.stderr)
                native = json.loads((base / 'native.json').read_text())
                self.assertEqual(native['writes'], 8)
                self.assertEqual(len(native['qbit']), 2)
                self.assertEqual(len(native['prowlarr']['/applications']), 2)
                for app in media_setup.ROOTS:
                    self.assertEqual(len(native[app + '-root']), 1)
                    self.assertEqual(len(native[app]['/downloadclient']), 1)
                final = json.loads((base / 'wizard/wizard.json').read_text())
                self.assertTrue(onboarding.ok(final, 'radarr', 'configured'))
                self.assertFalse(onboarding.ok(final, 'radarr', 'verified'))
                self.assertFalse(onboarding.ok(final, 'radarr', 'confirmed'))
                self.assertEqual(before, (media.stat().st_ino, media.stat().st_nlink, media.stat().st_mode, media.stat().st_mtime_ns))
                self.assertEqual(link.read_bytes(), b'untouched existing media')
                self.assertEqual((base / 'native.json').stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--worker': worker(Path(sys.argv[2]), int(sys.argv[3]))
    else: unittest.main()
