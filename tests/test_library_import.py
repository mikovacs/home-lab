"""Explicit existing-title mapping never searches or mutates media files."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import library_import as m
import homelab as h


class API:
    def __init__(self, app):
        self.app = app; self.rows = []; self.writes = []
        self.metadata = {'title': 'Reviewed title', 'year': 2020, 'tmdbId': 42, 'tvdbId': 42,
                         'seasons': [{'seasonNumber': 1, 'monitored': True}]}
    def request(self, method, path, data=None, **kwargs):
        if method == 'POST':
            self.writes.append((path, deepcopy(data))); self.rows.append(deepcopy(data)); return deepcopy(data)
        if path == '/qualityprofile': return [{'id': 1}]
        if path == '/rootfolder': return [{'path': m.ROOTS[self.app]}]
        if path.endswith('/lookup'):
            assert kwargs['query']['term'] in ('tmdb:42', 'tvdb:42')
            return [deepcopy(self.metadata)]
        return deepcopy(self.rows)


class LibraryImportTests(unittest.TestCase):
    def test_unmonitored_registration_and_retry_preserve_hardlinks(self):
        for app in ('radarr', 'sonarr'):
            with self.subTest(app=app), tempfile.TemporaryDirectory() as temporary, patch.object(h, 'check_media'):
                root = Path(temporary).resolve(); c = {'MEDIA_ROOT': str(root)}
                folder = root / Path(m.ROOTS[app]).relative_to('/data') / 'Reviewed title'; folder.mkdir(parents=True)
                media = folder / 'existing.mkv'; media.write_bytes(b'existing fixture')
                download = root / 'seed.mkv'; os.link(media, download)
                before = (media.stat().st_ino, media.stat().st_nlink, media.read_bytes())
                api = API(app); path = m.ROOTS[app] + '/Reviewed title'
                review = m.plan(c, api, app, path, 42, 1)
                m.apply(c, api, review)
                m.apply(c, api, m.plan(c, api, app, path, 42, 1))
                self.assertEqual(len(api.writes), 1)
                body = api.writes[0][1]; self.assertFalse(body['monitored']); self.assertEqual(body['addOptions']['monitor'], 'none')
                self.assertFalse(any(value for key, value in body['addOptions'].items() if key.startswith('searchFor')))
                if app == 'sonarr':
                    self.assertEqual(body['monitorNewItems'], 'none'); self.assertFalse(body['seasons'][0]['monitored'])
                self.assertEqual(before, (media.stat().st_ino, media.stat().st_nlink, media.read_bytes()))
                self.assertEqual(media.stat().st_ino, download.stat().st_ino)

    def test_conflicting_existing_mapping_is_never_modified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve(); c = {'MEDIA_ROOT': str(root)}
            (root / 'media/movies/Title').mkdir(parents=True)
            api = API('radarr'); api.rows = [{'tmdbId': 42, 'path': '/data/media/movies/Other', 'monitored': True}]
            with self.assertRaises(h.SafetyError): m.plan(c, api, 'radarr', '/data/media/movies/Title', 42, 1)
            self.assertEqual(api.writes, [])

    def test_symlink_path_traversal_and_wrong_metadata_are_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve(); c = {'MEDIA_ROOT': str(root)}
            folder = root / 'media/movies/Title'; folder.mkdir(parents=True)
            (folder.parent / 'Alias').symlink_to(folder)
            api = API('radarr')
            for path in ('/data/media/movies/Alias', '/data/media/movies/../Title', '/data/media/movies/Title/nested'):
                with self.assertRaises(h.SafetyError): m.plan(c, api, 'radarr', path, 42, 1)
            api.metadata['tmdbId'] = 999
            with self.assertRaises(h.SafetyError): m.plan(c, api, 'radarr', '/data/media/movies/Title', 42, 1)
            self.assertEqual(api.writes, [])
