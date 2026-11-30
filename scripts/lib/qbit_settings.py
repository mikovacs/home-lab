"""Reviewed qBittorrent preferences; never relocate existing torrents or delete data."""
from dataclasses import dataclass, field
import json
import math

import homelab as h


@dataclass
class Plan:
    before: dict
    desired: dict
    torrents: list = field(repr=False)
    changes: dict


def plan(api, ratio, minutes):
    h.require(isinstance(ratio, (int, float)) and math.isfinite(ratio) and (ratio == -1 or 1 <= ratio <= 100),
              'Use -1 for unlimited or a reviewed ratio between 1 and 100')
    h.require(isinstance(minutes, int) and (minutes == -1 or 60 <= minutes <= 525600),
              'Use -1 for unlimited or a reviewed seeding duration of 60–525600 minutes')
    layout = h.media_layout(getattr(api, 'c', {}))
    desired = {'save_path': '/data/' + layout['COMPLETE_DIR'], 'temp_path': '/data/' + layout['INCOMPLETE_DIR'],
               'temp_path_enabled': True, 'auto_tmm_enabled': False, 'listen_port': 6881,
               'random_port': False, 'upnp': False, 'max_ratio_act': 0,
               'max_ratio_enabled': ratio != -1, 'max_ratio': ratio,
               'max_seeding_time_enabled': minutes != -1, 'max_seeding_time': minutes}
    raw = api.request('GET', '/app/preferences')
    h.require(isinstance(raw, dict) and set(desired) <= set(raw), 'Unsupported qBittorrent preferences schema')
    before = {key: raw[key] for key in desired}
    for key in ('save_path', 'temp_path'):
        h.require(isinstance(before[key], str), 'Invalid qBittorrent path setting')
        before[key] = before[key].rstrip('/')
    rows = api.request('GET', '/torrents/info')
    h.require(isinstance(rows, list), 'Cannot establish existing torrent inventory')
    torrents = sorted(x['hash'] for x in rows)
    changes = {key: value for key, value in desired.items() if before[key] != value}
    path_changes = {'save_path', 'temp_path', 'temp_path_enabled', 'auto_tmm_enabled'} & set(changes)
    h.require(not torrents or not path_changes, 'Existing torrents prevent automatic path/TMM changes; preserve them and review native settings manually')
    return Plan(before, desired, torrents, changes)


def apply(api, ratio, minutes, reviewed):
    h.require(plan(api, ratio, minutes) == reviewed, 'qBittorrent settings/torrent inventory changed after review')
    if reviewed.changes:
        api.request('POST', '/app/setPreferences', {'json': json.dumps(reviewed.changes)}, form=True, raw=True)
    h.require(not plan(api, ratio, minutes).changes, 'qBittorrent preferences did not persist')
