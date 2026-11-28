"""Reconcile native media providers using the running version's schema and test API."""
from copy import deepcopy
from dataclasses import dataclass, field

import homelab as h


@dataclass
class Provider:
    app: str
    endpoint: str
    label: str
    create: bool
    payload: dict = field(repr=False)
    expected: dict = field(repr=False)
    properties: dict = field(repr=False)


def fields(resource):
    rows = resource.get('fields', [])
    h.require(isinstance(rows, list) and all(isinstance(x, dict) and isinstance(x.get('name'), str) for x in rows),
              'Native provider fields are malformed')
    result = {x['name']: x.get('value') for x in rows}
    h.require(len(result) == len(rows), 'Duplicate native provider fields')
    return result


def matches(resource, expected, properties):
    values = fields(resource)
    return all(values.get(k) == v for k, v in expected.items()) and all(resource.get(k) == v for k, v in properties.items())


def provider(api, app, endpoint, implementation, label, expected, private, properties):
    rows = api.request('GET', endpoint)
    h.require(isinstance(rows, list), 'Invalid provider listing')
    candidates = [x for x in rows if x.get('implementation') == implementation or x.get('name') == label]
    h.require(len(candidates) <= 1, 'Ambiguous existing ' + label + '; review duplicates without overwriting')
    if candidates:
        existing = candidates[0]
        h.require(existing.get('implementation') == implementation and isinstance(existing.get('id'), int)
                  and existing['id'] > 0 and matches(existing, expected, properties),
                  'Existing ' + label + ' conflicts with the reviewed internal connection or cleanup policy')
        # The native test endpoint resolves masked secret fields using the existing id.
        return Provider(app, endpoint, label, False, deepcopy(existing), expected, properties)
    schemas = api.request('GET', endpoint + '/schema')
    schemas = [x for x in schemas if x.get('implementation') == implementation]
    h.require(len(schemas) == 1, 'Expected exactly one native schema for ' + implementation)
    payload = deepcopy(schemas[0])
    available = fields(payload)
    h.require((set(expected) | set(private)) <= set(available), 'Running provider schema does not support the required fields')
    payload.pop('id', None)
    payload.pop('presets', None)
    payload.update(name=label, **properties)
    for item in payload['fields']:
        if item['name'] in expected: item['value'] = expected[item['name']]
        if item['name'] in private: item['value'] = private[item['name']]
    return Provider(app, endpoint, label, True, payload, expected, properties)


def plan(arrs, prowlarr, username, password):
    result = []
    for app, category in (('radarr', 'movies'), ('sonarr', 'tv')):
        expected = {'host': 'qbittorrent', 'port': 8080, 'useSsl': False,
                    'movieCategory' if app == 'radarr' else 'tvCategory': category,
                    'username': username}
        properties = {'enable': True, 'removeCompletedDownloads': False, 'removeFailedDownloads': False}
        result.append(provider(arrs[app], app, '/downloadclient', 'QBittorrent', 'HomeLab qBittorrent',
                               expected, {'password': password}, properties))
    for app, port in (('radarr', 7878), ('sonarr', 8989)):
        expected = {'baseUrl': f'http://{app}:{port}', 'prowlarrUrl': 'http://prowlarr:9696'}
        result.append(provider(prowlarr, 'prowlarr', '/applications', app.title(), 'HomeLab ' + app.title(),
                               expected, {'apiKey': arrs[app].headers['X-Api-Key']}, {'syncLevel': 'addOnly'}))
    # Creation of an enabled Prowlarr application schedules sync. Include this inventory
    # in the review and optimistic concurrency check; never issue global force-sync.
    indexers = prowlarr.request('GET', '/indexer')
    h.require(isinstance(indexers, list), 'Invalid Prowlarr indexer listing')
    return result, indexers


def summary(review):
    providers, indexers = review
    lines = [('Create and test ' if item.create else 'Reuse and test ') + item.app + ': ' + item.label
             for item in providers]
    lines.append('Prowlarr mode: Add/Remove Only; native future indexer removals propagate. No forced/global sync.')
    lines.append('Enabled Prowlarr indexers considered on application creation: ' +
                 ', '.join(str(x.get('id')) + ' ' + str(x.get('name', '?')) for x in indexers if x.get('enable')))
    return lines


def apply(arrs, prowlarr, username, password, reviewed):
    h.require(plan(arrs, prowlarr, username, password) == reviewed,
              'Native media configuration changed after review; build a new plan')
    providers, _ = reviewed
    clients = {**arrs, 'prowlarr': prowlarr}
    # Check every new/existing connection before saving any provider. Never force-save.
    for item in providers:
        clients[item.app].request('POST', item.endpoint + '/test', item.payload)
    for item in providers:
        if item.create: clients[item.app].request('POST', item.endpoint, item.payload)
    after, _ = plan(arrs, prowlarr, username, password)
    h.require(all(not item.create for item in after), 'Media providers were not persisted; inspect before retrying')
    for item in after:
        clients[item.app].request('POST', item.endpoint + '/test', item.payload)
    return after


def sync(prowlarr, arrs, reviewed):
    """Target only the reviewed applications via update events, not global removal sync."""
    providers, indexers = reviewed
    selected = [x for x in providers if x.app == 'prowlarr']
    h.require(len(selected) == 2 and all(not x.create for x in selected), 'Create both native application providers first')
    current = prowlarr.request('GET', '/applications')
    h.require(prowlarr.request('GET', '/indexer') == indexers, 'Indexer configuration changed after review')
    for item in selected:
        rows = [x for x in current if x.get('id') == item.payload['id']]
        h.require(len(rows) == 1 and rows[0] == item.payload, 'Application changed after sync review')
        prowlarr.request('POST', '/applications/test', item.payload)
    for item in selected:
        # Prowlarr's ProviderUpdated event syncs this application without removeRemote.
        prowlarr.request('PUT', '/applications/' + str(item.payload['id']), item.payload)
    return verify_sync(arrs, indexers)


def verify_sync(arrs, indexers):
    """Read back concrete remote indexers; command success alone is insufficient."""
    enabled = {str(x['id']) for x in indexers if x.get('enable')}
    h.require(enabled, 'Configure and test a personal indexer before sync verification')
    observed = {}
    for app, api in arrs.items():
        rows = api.request('GET', '/indexer')
        ids = set()
        for row in rows:
            url = fields(row).get('baseUrl', '')
            prefix = 'http://prowlarr:9696/'
            if isinstance(url, str) and url.startswith(prefix):
                ids.add(url[len(prefix):].split('/')[0])
        observed[app] = sorted(enabled & ids)
        # Indexer categories may support only movies or TV. Report IDs per destination;
        # require at least one mapped indexer per app, never assert every one must match.
        h.require(observed[app], 'No Prowlarr indexer observed in ' + app + '; wait for sync, check categories and retry verification')
    return observed
