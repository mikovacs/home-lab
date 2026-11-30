"""Register one explicitly mapped existing title, unmonitored and without search."""
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

import homelab as h
from media_setup import ROOTS, library_roots


@dataclass
class Plan:
    app: str
    path: str
    title: str
    year: int
    external_id: int
    profile: int
    create: bool
    directory_identity: tuple
    payload: dict = field(repr=False)


def existing_folder(c, app, container_path):
    h.require(app in ROOTS, 'Choose Radarr or Sonarr')
    root = Path(library_roots(c)[app])
    path = Path(container_path)
    h.require(path.parent == root and path.name not in ('', '.', '..') and str(path) == container_path,
              'Choose one direct existing title directory below the managed library root')
    local_root = Path(c['MEDIA_ROOT']) / root.relative_to('/data')
    local = local_root / path.name
    h.require(local.is_dir() and local.resolve() == local and local_root.resolve() == local_root,
              'Title directory must exist without symlink traversal')
    info = local.stat()
    h.require(info.st_dev == local_root.stat().st_dev, 'Title directory crosses a filesystem boundary')
    return info.st_dev, info.st_ino


def plan(c, api, app, path, external_id, profile):
    identity = existing_folder(c, app, path)
    h.require(isinstance(external_id, int) and external_id > 0 and isinstance(profile, int) and profile > 0,
              'Choose explicit positive metadata and quality-profile IDs')
    endpoint, key, prefix = ('/movie', 'tmdbId', 'tmdb') if app == 'radarr' else ('/series', 'tvdbId', 'tvdb')
    profiles = api.request('GET', '/qualityprofile')
    h.require(sum(x.get('id') == profile for x in profiles) == 1, 'Selected native quality profile does not exist')
    roots = api.request('GET', '/rootfolder')
    h.require(any(x.get('path') == library_roots(c)[app] for x in roots), 'Register the existing managed root with m > paths first')
    rows = api.request('GET', endpoint)
    candidates = [x for x in rows if x.get(key) == external_id or x.get('path') == path]
    h.require(len(candidates) <= 1, 'Title ID/path matches multiple native entries; review without edits')
    if candidates:
        payload = candidates[0]
        h.require(payload.get(key) == external_id and payload.get('path') == path
                  and payload.get('qualityProfileId') == profile and payload.get('monitored') is False,
                  'Existing title mapping or monitoring conflicts; no automatic updates')
        if app == 'sonarr':
            h.require(payload.get('monitorNewItems') == 'none' and all(not x.get('monitored') for x in payload.get('seasons', [])),
                      'Existing Sonarr season monitoring conflicts')
    else:
        matches = api.request('GET', endpoint + '/lookup', query={'term': prefix + ':' + str(external_id)})
        matches = [x for x in matches if x.get(key) == external_id]
        h.require(len(matches) == 1 and matches[0].get('title'), 'Metadata lookup did not return exactly the selected title ID')
        payload = deepcopy(matches[0]); payload.pop('id', None)
        payload.update(path=path, rootFolderPath=library_roots(c)[app], qualityProfileId=profile, monitored=False)
        options = {'monitor': 'none', 'ignoreEpisodesWithFiles': True, 'ignoreEpisodesWithoutFiles': True}
        if app == 'radarr': options.update(searchForMovie=False, addMethod='manual')
        else:
            payload.update(monitorNewItems='none', seasonFolder=True)
            for season in payload.get('seasons', []): season['monitored'] = False
            options.update(searchForMissingEpisodes=False, searchForCutoffUnmetEpisodes=False)
        payload['addOptions'] = options
    return Plan(app, path, payload.get('title', ''), payload.get('year', 0), external_id, profile,
                not candidates, identity, payload)


def apply(c, api, reviewed):
    h.check_media(c)
    current = plan(c, api, reviewed.app, reviewed.path, reviewed.external_id, reviewed.profile)
    h.require(current == reviewed, 'Title mapping, directory or native configuration changed after review')
    endpoint = '/movie' if reviewed.app == 'radarr' else '/series'
    if reviewed.create: api.request('POST', endpoint, reviewed.payload)
    after = plan(c, api, reviewed.app, reviewed.path, reviewed.external_id, reviewed.profile)
    h.require(not after.create, 'Title registration not observed; inspect before retrying')
    return after


def batch_plan(c, clients, entries):
    """All explicit mappings are checked before the first application write."""
    h.require(isinstance(entries, list) and 0 < len(entries) <= 500, 'Provide 1–500 explicit title mappings')
    identities = set(); paths = set(); result = []
    for row in entries:
        h.require(isinstance(row, dict) and set(row) == {'app', 'path', 'external_id', 'profile'},
                  'Each mapping needs exactly app, path, external_id and profile')
        app = row['app']; h.require(isinstance(app, str) and app in clients and isinstance(row['path'], str)
                                   and type(row['external_id']) is int and type(row['profile']) is int,
                                   'Unsupported batch application/path/ID types')
        identity = (app, row['external_id']); directory = (app, row['path'])
        h.require(identity not in identities and directory not in paths, 'Duplicate title identity or directory in batch')
        identities.add(identity); paths.add(directory)
        result.append(plan(c, clients[app], **row))
    return result


def batch_apply(c, clients, entries, reviewed):
    h.check_media(c)
    h.require(batch_plan(c, clients, entries) == reviewed, 'Batch changed after review; no registrations performed')
    for item in reviewed: apply(c, clients[item.app], item)
    after = batch_plan(c, clients, entries)
    h.require(all(not item.create for item in after), 'Some registrations remain pending; rerun the same manifest')
    return after
