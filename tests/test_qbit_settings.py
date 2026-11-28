"""Seeding preferences cannot trigger deletion or relocate existing torrents."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import qbit_settings as m
import homelab as h


class API:
    def __init__(self):
        self.values = {'save_path': '/old', 'temp_path': '/old/tmp', 'temp_path_enabled': False,
                       'auto_tmm_enabled': True, 'listen_port': 1234, 'random_port': True, 'upnp': True,
                       'max_ratio_act': 1, 'max_ratio_enabled': False, 'max_ratio': -1,
                       'max_seeding_time_enabled': False, 'max_seeding_time': -1,
                       'web_ui_password': 'never-show', 'unrelated': 'retain'}
        self.torrents = []; self.writes = []
    def request(self, method, path, data=None, **kwargs):
        if method == 'GET': return deepcopy(self.values if path == '/app/preferences' else self.torrents)
        assert path == '/app/setPreferences' and kwargs == {'form': True, 'raw': True}
        self.writes.append(deepcopy(data)); self.values.update(json.loads(data['json']))


class QbitSettingsTests(unittest.TestCase):
    def test_fresh_setup_and_rerun_never_configure_removal(self):
        api = API(); review = m.plan(api, 2.0, -1)
        self.assertNotIn('never-show', repr(review))
        m.apply(api, 2.0, -1, review)
        m.apply(api, 2.0, -1, m.plan(api, 2.0, -1))
        self.assertEqual(len(api.writes), 1)
        self.assertEqual(api.values['max_ratio_act'], 0)
        self.assertEqual(api.values['unrelated'], 'retain')
        self.assertFalse(api.values['upnp']); self.assertFalse(api.values['auto_tmm_enabled'])

    def test_existing_torrents_block_path_changes_before_writes(self):
        api = API(); api.torrents = [{'hash': 'existing'}]
        with self.assertRaises(h.SafetyError): m.plan(api, -1, -1)
        self.assertEqual(api.writes, [])

    def test_concurrent_torrent_arrival_blocks_fresh_path_setup(self):
        api = API(); review = m.plan(api, -1, -1)
        api.torrents = [{'hash': 'arrived-after-review'}]
        with self.assertRaises(h.SafetyError): m.apply(api, -1, -1, review)
        self.assertEqual(api.writes, [])

    def test_existing_torrents_can_keep_paths_and_review_stop_only_limits(self):
        api = API(); m.apply(api, -1, -1, m.plan(api, -1, -1))
        api.torrents = [{'hash': 'existing', 'ratioLimit': 5}]
        m.apply(api, 2, 1440, m.plan(api, 2, 1440))
        self.assertEqual(api.torrents[0]['ratioLimit'], 5)
        for invalid in (float('nan'), float('inf'), 0):
            with self.assertRaises(h.SafetyError): m.plan(api, invalid, -1)
