"""Application evidence is independent from stack startup and operator acceptance."""
from datetime import datetime, timezone

import homelab as h

# name: stack, native acceptance instructions (never inferred from HTTP redirects).
APPS = {
    'tribu': ('family', 'Create the first owner only on an empty instance; test fresh owner/member login, denied registration, logout, calendar, shopping and chores, backup recovery and restart persistence. Test Authentik SSO with allowed and denied users, verified-email linking/invitations, native recovery and external tunnel access. Native acceptance is manual.'),
    'radarr': ('media', 'Test fresh OIDC login/logout and a denied user; test qBittorrent, root paths and unmonitored library import without search.'),
    'sonarr': ('media', 'Test native login, qBittorrent tv category and unmonitored existing-library import without search.'),
    'prowlarr': ('media', 'Test the personal indexer and both Radarr/Sonarr application connections, then synchronize.'),
    'qbittorrent': ('media', 'Change the initial password; test fresh login, movies/tv categories, /data paths, connectivity and seeding policy.'),
    'jellyfin': ('media', 'Test owner and viewer login, TV/tablet playback, LAN classification and the configured remote per-stream bitrate.'),
    'bazarr': ('media', 'Test both arr connections, Hungarian subtitles, English fallback and selected provider credentials.'),
    'files': ('storage', 'Test fresh native OIDC and recovery login; verify allowed and denied folders with a normal user.'),
    'uptime-kuma': ('monitoring', 'Test monitor failures and recovery; deliver a notification to the chosen recipient and enable it on selected monitors.'),
    'beszel': ('monitoring', 'Verify host-agent metrics and version, operation without Docker socket access and agent restart after reboot.'),
    'homepage': ('management', 'Test allowed and denied users and configured application links.'),
    'dockge': ('management', 'Test private access and denied external access; verify the source mount after a release change.'),
    'n8n': ('automation', 'Test native owner login behind ForwardAuth and an authenticated disposable workflow; Community has no native SSO.'),
    'open-webui': ('ai', 'Test owner/recovery and OIDC login; remove bootstrap secrets; approve a model download explicitly and test inference within resource limits.'),
}
PROFILES = {'bazarr': 'bazarr', 'dockge': 'admin'}


def selected(stacks, profiles=''):
    return [name for name, (stack, _) in APPS.items() if stack in stacks
            and (name not in PROFILES or PROFILES[name] in profiles.split(','))]


def record(state, name, field, value=True):
    h.require(name in APPS and field in ('configured', 'started', 'verified', 'confirmed'), 'Unknown application evidence')
    entry = state.setdefault('apps', {}).setdefault(name, {})
    entry[field] = {'ok': bool(value), 'at': datetime.now(timezone.utc).isoformat()}
    # Rechecking a failed prerequisite invalidates dependent acceptance.
    if not value:
        for dependent in {'configured': ('verified', 'confirmed'), 'started': ('verified', 'confirmed'),
                          'verified': ('confirmed',), 'confirmed': ()}[field]:
            entry.pop(dependent, None)


def ok(state, name, field):
    return state.get('apps', {}).get(name, {}).get(field, {}).get('ok') is True


def probe(c, name, *, token=None, username=None, password=None, otp=''):
    """Authenticated read-only native API check; no credentials in argv or output."""
    from media_setup import LocalAPI
    if name in ('qbittorrent', 'files', 'uptime-kuma'):
        h.require(isinstance(username, str) and username and isinstance(password, str) and password,
                  'Enter native credentials through hidden input')
    if name in ('radarr', 'sonarr', 'prowlarr'):
        result = LocalAPI(c, name).request('GET', '/system/status')
        h.require(isinstance(result, dict) and bool(result.get('version')), 'Native API did not report its version')
    elif name == 'jellyfin':
        result = LocalAPI(c, name, token).request('GET', '/System/Info')
        h.require(isinstance(result, dict) and result.get('Version'), 'Native Jellyfin information missing')
    elif name == 'bazarr':
        result = LocalAPI(c, name, token).request('GET', '/system/status')
        h.require(isinstance(result, dict) and result.get('data', {}).get('bazarr_version'), 'Native Bazarr version missing')
    elif name == 'qbittorrent':
        api = LocalAPI(c, name)
        try:
            api.login(username, password)
            h.require(isinstance(api.request('GET', '/app/preferences'), dict), 'Native preferences unavailable')
        finally: api.logout()
    elif name == 'files':
        from files_setup import FilesAPI
        api = FilesAPI(c)
        try:
            api.login(username, password, otp)
            h.require(api.request('GET', '/users', query={'username': 'self'}).get('username') == username, 'Unexpected native account')
        finally: api.logout()
    elif name == 'uptime-kuma':
        from kuma_setup import API
        API(c, username, password, otp).snapshot()
    else:
        raise h.SafetyError('No native API probe implemented for this app; use manual acceptance')
    # This proves native API availability, not browser login or complete integration.
    return True


def pending_bootstrap(c):
    from pathlib import Path
    root = Path(c['SECRETS_ROOT'])
    # Inventory only: never open or print secret contents.
    names = ['webui-bootstrap.env', 'files-bootstrap.json', 'files-bootstrap.verified']
    names += [path.name for path in root.glob('*.pending')]
    return sorted(name for name in set(names) if (root / name).exists() or (root / name).is_symlink())
