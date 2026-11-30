"""Native Jellyfin initialization, additive libraries and narrowly reviewed access."""
from copy import copy, deepcopy
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets

import homelab as h
from media_setup import NativeHTTPError, library_roots

LIBRARY_OPTIONS = {
    'EnableRealtimeMonitor': False, 'EnableLUFSScan': False, 'EnableChapterImageExtraction': False,
    'ExtractChapterImagesDuringLibraryScan': False, 'EnableTrickplayImageExtraction': False,
    'ExtractTrickplayImagesDuringLibraryScan': False, 'SaveLocalMetadata': False,
    'SaveSubtitlesWithMedia': False, 'SaveLyricsWithMedia': False, 'SaveTrickplayWithMedia': False,
    'EnableInternetProviders': False, 'MetadataSavers': [], 'SubtitleDownloadLanguages': [],
}


def password_check(password):
    h.require(isinstance(password, str) and len(password) >= 14 and not any(x in password for x in ('\n', '\r', '\x00')),
              'Use a password of at least 14 characters without control characters')


def authenticate(api, name, password):
    result = api.request('POST', '/Users/AuthenticateByName', {'Username': name, 'Pw': password})
    h.require(isinstance(result, dict) and result.get('AccessToken') and result.get('User', {}).get('Id'),
              'Native Jellyfin login did not return a user/session')
    return result


def session(api, token):
    h.require(re.fullmatch(r'[A-Za-z0-9._~-]+', token), 'Malformed native Jellyfin session token')
    authenticated = copy(api); authenticated.headers = {**api.headers, 'Authorization': 'MediaBrowser Token="' + token + '"'}
    return authenticated


def bootstrap(api, name, password):
    """Resume after any acknowledged or ambiguous startup write; never reset a password."""
    password_check(password)
    h.require(name.strip() == name and name and not any(ord(x) < 32 for x in name), 'Choose a nonempty owner name')
    public = api.request('GET', '/System/Info/Public')
    h.require(isinstance(public.get('StartupWizardCompleted'), bool), 'Unsupported Jellyfin startup state')
    try: login = authenticate(api, name, password)
    except NativeHTTPError as error:
        if error.status != 401: raise
        h.require(not public['StartupWizardCompleted'], 'Existing Jellyfin owner login failed; no bootstrap/reset allowed')
        # The pinned server refuses this update once the first user has a password.
        api.request('GET', '/Startup/User')
        api.request('POST', '/Startup/User', {'Name': name, 'Password': password})
        login = authenticate(api, name, password)
    h.require(login['User'].get('Policy', {}).get('IsAdministrator') is True, 'Bootstrap requires the native owner account')
    authenticated = session(api, login['AccessToken'])
    try:
        if not public['StartupWizardCompleted']: authenticated.request('POST', '/Startup/Complete')
        h.require(authenticated.request('GET', '/System/Info/Public').get('StartupWizardCompleted') is True,
                  'Jellyfin startup completion not observed')
        return login['User']['Id']
    finally:
        authenticated.request('POST', '/Sessions/Logout')


@dataclass
class LibraryPlan:
    existing: list = field(repr=False)
    missing: list


def library_plan(api):
    existing = api.request('GET', '/Library/VirtualFolders')
    h.require(isinstance(existing, list), 'Unsupported native library listing')
    missing = []
    roots = library_roots(getattr(api, 'c', {}))
    for name, kind, path in [('Movies', 'movies', roots['radarr']), ('TV', 'tvshows', roots['sonarr'])]:
        candidates = [x for x in existing if x.get('Name') == name or path in x.get('Locations', [])]
        h.require(len(candidates) <= 1, 'Duplicate library name/path: ' + name)
        if candidates:
            h.require(candidates[0].get('CollectionType') == kind and candidates[0].get('Locations') == [path],
                      'Existing library type/path conflicts: ' + name)
        else: missing.append({'name': name, 'collectionType': kind, 'paths': path, 'refreshLibrary': 'false'})
    return LibraryPlan(existing, missing)


def library_apply(api, reviewed):
    h.require(library_plan(api) == reviewed, 'Libraries changed after review')
    for query in reviewed.missing:
        api.request('POST', '/Library/VirtualFolders', {'LibraryOptions': deepcopy(LIBRARY_OPTIONS)}, query=query)
    h.require(not library_plan(api).missing, 'Native libraries did not persist')


@dataclass
class NetworkPlan:
    before: dict = field(repr=False)
    after: dict = field(repr=False)
    changes: dict


def network_plan(api, c):
    from radarr_proxy import address
    proxy = str(address(c.get('TRAEFIK_PROXY_IP', '')))
    lan = ipaddress.IPv4Network(c['LAN_CIDR'], strict=True)
    h.require(ipaddress.IPv4Address(c['LAN_IP']) in lan and lan.is_private, 'Choose the actual private LAN only')
    before = api.request('GET', '/System/Configuration/network')
    desired = {'LocalNetworkSubnets': [str(lan)], 'KnownProxies': [proxy], 'EnableUPnP': False, 'AutoDiscovery': False}
    h.require(set(desired) <= set(before), 'Unsupported Jellyfin network schema')
    for key in ('LocalNetworkSubnets', 'KnownProxies'):
        h.require(before[key] in ([], desired[key]), 'Existing Jellyfin ' + key + ' conflicts; review without widening trust')
    after = {**before, **desired}
    return NetworkPlan(before, after, {key: value for key, value in desired.items() if before[key] != value})


def network_apply(api, c, reviewed):
    h.require(network_plan(api, c) == reviewed, 'Jellyfin network configuration changed after review')
    if reviewed.changes: api.request('POST', '/System/Configuration/network', reviewed.after)
    h.require(api.request('GET', '/System/Configuration/network') == reviewed.after, 'Network configuration readback differs')


@dataclass
class ViewerPlan:
    user_id: str
    name: str
    before: dict = field(repr=False)
    after: dict = field(repr=False)
    libraries: list


def viewer_plan(api, name, libraries, remote=False):
    folders = api.request('GET', '/Library/VirtualFolders')
    available = {x['ItemId'] for x in folders}
    h.require(libraries and len(libraries) == len(set(libraries)) and set(libraries) <= available,
              'Choose exact existing Jellyfin library IDs')
    rows = [x for x in api.request('GET', '/Users') if x.get('Name', '').casefold() == name.casefold()]
    h.require(len(rows) == 1, 'Choose exactly one existing native viewer')
    user = rows[0]; before = user['Policy']
    h.require(before.get('IsAdministrator') is False, 'Never replace an administrator policy with a viewer policy')
    after = deepcopy(before)
    after.update(EnableAllFolders=False, EnabledFolders=sorted(libraries), EnableContentDeletion=False,
                 EnableContentDeletionFromFolders=[], EnableContentDownloading=False, EnablePublicSharing=False,
                 EnableCollectionManagement=False, EnableSubtitleManagement=False, EnableLyricManagement=False,
                 EnableMediaConversion=False, EnableSyncTranscoding=False, EnableLiveTvAccess=False,
                 EnableLiveTvManagement=False, EnableRemoteControlOfOtherUsers=False, EnableSharedDeviceControl=False,
                 EnableRemoteAccess=bool(remote))
    return ViewerPlan(user['Id'], user['Name'], before, after, sorted(libraries))


def viewer_apply(api, reviewed):
    current = viewer_plan(api, reviewed.name, reviewed.libraries, reviewed.after['EnableRemoteAccess'])
    h.require(current == reviewed, 'Viewer policy changed after review')
    if reviewed.before != reviewed.after:
        api.request('POST', '/Users/' + reviewed.user_id + '/Policy', reviewed.after)
    after = viewer_plan(api, reviewed.name, reviewed.libraries, reviewed.after['EnableRemoteAccess'])
    h.require(after.before == reviewed.after, 'Viewer policy readback differs')


def create_viewer(api, anonymous, c, name, password, libraries, remote=False):
    """Random inaccessible bootstrap credential precedes account creation; recover by login."""
    password_check(password)
    h.require(re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', name), 'Use a simple unique viewer name')
    available = {x['ItemId'] for x in api.request('GET', '/Library/VirtualFolders')}
    h.require(libraries and len(set(libraries)) == len(libraries) and set(libraries) <= available, 'Choose existing library IDs first')
    root = Path(c['SECRETS_ROOT'])
    h.require(root.resolve() == root and root.stat().st_mode & 0o077 == 0, 'Viewer recovery requires a canonical private secret directory')
    path = root / ('jellyfin-viewer-' + hashlib.sha256(name.encode()).hexdigest()[:24] + '.pending')
    h.require(not path.is_symlink(), 'Viewer recovery file cannot be symlinked')
    rows = [x for x in api.request('GET', '/Users') if x.get('Name', '').casefold() == name.casefold()]
    h.require(len(rows) <= 1 and (not rows or path.exists()), 'Existing account is not a pending managed creation; use viewer policy review')
    intent = {'name': name, 'libraries': sorted(libraries), 'remote': bool(remote)}
    if path.exists():
        h.require(path.stat().st_mode & 0o077 == 0, 'Viewer recovery credentials must be private')
        pending = json.loads(path.read_text())
        h.require(all(pending.get(k) == v for k, v in intent.items()), 'Pending viewer intent conflicts; do not replace it')
    else:
        pending = {**intent, 'password': secrets.token_urlsafe(48)}
        h.atomic(path, json.dumps(pending) + '\n', 0o600)
    if not rows:
        api.request('POST', '/Users/New', {'Name': name, 'Password': pending['password']})
    try: login = authenticate(anonymous, name, pending['password'])
    except NativeHTTPError as error:
        if error.status != 401: raise
        # The final password write may have succeeded before the connection was lost.
        login = authenticate(anonymous, name, password)
    h.require(login['User'].get('Policy', {}).get('IsAdministrator') is False, 'Pending account unexpectedly has admin authority')
    session(anonymous, login['AccessToken']).request('POST', '/Sessions/Logout')
    reviewed = viewer_plan(api, name, libraries, remote)
    h.require(reviewed.user_id == login['User']['Id'], 'Pending viewer identity changed')
    viewer_apply(api, reviewed)
    api.request('POST', '/Users/Password', {'NewPw': password, 'ResetPassword': False}, query={'userId': reviewed.user_id})
    confirmed = authenticate(anonymous, name, password)
    session(anonymous, confirmed['AccessToken']).request('POST', '/Sessions/Logout')
    path.unlink()
    return reviewed.user_id
