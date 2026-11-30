import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import installer
import media_setup


class StorageLayoutTests(unittest.TestCase):
    def test_invalid_and_overlapping_directories(self):
        for path in ('../movies', '/movies', '.', 'media//movies', 'media/tv/child', 'media', 'x#y'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                h.required_dirs({'MOVIES_DIR': path})

    def test_reuse_checks_before_any_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c = {'MEDIA_ROOT': str(root), 'MEDIA_UUID': 'test', 'MOVIES_DIR': 'Film Archive',
                 'TV_DIR': 'Series', 'COMPLETE_DIR': 'Finished', 'INCOMPLETE_DIR': 'Temporary'}
            (root / 'Film Archive').mkdir()
            def defaults(label, default, *args): return default
            with patch.object(h, 'mounted', return_value=root), patch.object(installer, 'prompt', side_effect=defaults):
                with self.assertRaises(h.SafetyError): installer.configure_media_layout(c)
                (root / 'Series').symlink_to(root / 'Film Archive')
                with self.assertRaises(h.SafetyError): installer.configure_media_layout(c)
                (root / 'Series').unlink()
                (root / 'Series').mkdir()
                missing = installer.configure_media_layout(c)
                self.assertIn(root / 'Finished/tv', missing)
                self.assertFalse((root / 'Finished').exists())
                self.assertEqual(media_setup.library_roots(c)['radarr'], '/data/Film Archive')
                self.assertEqual(media_setup.categories(c)['tv'], '/data/Finished/tv')

    def test_device_number_maps_to_uuid_and_excludes_system_disk(self):
        import json
        rows = [{'path': '/dev/' + key, 'size': '1T', 'uuid': key, 'fstype': 'ext4',
                 'mountpoints': mounts} for key, mounts in [('os', ['/']), ('data', [None]), ('film', ['/mnt/library'])]]
        c = {'DATA_UUID': 'SET_ME', 'MEDIA_UUID': 'SET_ME'}
        with patch.object(h.shutil, 'which', return_value='/bin/lsblk'), patch.object(h, 'run', return_value=json.dumps({'blockdevices': rows})), patch.object(installer, 'prompt', side_effect=['1', '2']), contextlib.redirect_stdout(io.StringIO()):
            installer.choose_disks(c)
        self.assertEqual(c, {'DATA_UUID': 'data', 'MEDIA_UUID': 'film'})

    def test_single_disk_preparation_requires_confirmation_and_never_edits_fstab(self):
        c = {'STORAGE_LAYOUT': 'single', 'DATA_UUID': 'os', 'MEDIA_UUID': 'os',
             'DATA_ROOT': '/srv/homelab/data', 'MEDIA_ROOT': '/srv/homelab/media'}
        with patch.object(h, 'system_directory', side_effect=lambda c, role, **kw: Path(c[role + '_ROOT'])), \
             patch.object(h, 'run') as run, patch.object(h, 'mkdir_new') as mkdir, patch.object(h, 'root_only'):
            h.mount_storage(c, dry=True)
            with self.assertRaises(h.SafetyError): h.mount_storage(c)
            mkdir.assert_not_called()
            h.mount_storage(c, confirmed=True)
            self.assertEqual([call.args[0] for call in mkdir.call_args_list],
                             [Path(c['DATA_ROOT']), Path(c['MEDIA_ROOT'])])
            h.configure_storage(c, confirmed=True)
            run.assert_not_called()

    def test_single_disk_checks_uuid_filesystem_and_mount_target(self):
        import json
        import stat
        from types import SimpleNamespace
        c = {'DATA_ROOT': '/srv/homelab/data', 'DATA_UUID': 'os', 'STORAGE_LAYOUT': 'single'}
        def st(path, **kwargs):
            return SimpleNamespace(st_mode=stat.S_IFBLK if '/dev/' in str(path) else stat.S_IFDIR,
                                   st_dev=42, st_rdev=42)
        with patch.object(h, 'safe_path', side_effect=Path), patch.object(Path, 'stat', st), \
             patch.object(Path, 'exists', return_value=True), patch.object(Path, 'is_dir', return_value=True), \
             patch.object(Path, 'is_block_device', return_value=True), patch.object(h, 'run') as run:
            info = {'target': '/', 'fstype': 'ext4', 'options': 'rw', 'uuid': 'os'}
            run.return_value = json.dumps({'filesystems': [info]})
            self.assertEqual(h.storage_root(c, 'DATA'), Path(c['DATA_ROOT']))
            for mismatch in [{'target':'/srv'}, {'uuid':'replacement'}, {'fstype':'tmpfs'}, {'options':'ro'}]:
                run.return_value = json.dumps({'filesystems': [{**info, **mismatch}]})
                with self.subTest(mismatch=mismatch), self.assertRaises(h.SafetyError): h.storage_root(c, 'DATA')

    def test_external_media_requires_its_own_mount_even_with_system_data(self):
        c = {'STORAGE_LAYOUT': 'external-media', 'DATA_ROOT': '/srv/homelab/data', 'DATA_UUID': 'os',
             'MEDIA_ROOT': '/mnt/media', 'MEDIA_UUID': 'external'}
        with patch.object(h, 'system_directory') as system, patch.object(h, 'mounted', side_effect=h.SafetyError) as mounted:
            h.storage_root(c, 'DATA')
            system.assert_called_once_with(c, 'DATA')
            with self.assertRaises(h.SafetyError): h.storage_root(c, 'MEDIA', media=True)
            mounted.assert_called_once_with('/mnt/media', 'external', media=True)
