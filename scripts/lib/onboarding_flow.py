"""Ordered onboarding tasks; execution evidence never substitutes for acceptance."""
import re
import homelab as h

# Stable task ID, title, installer method, fixed action, manual handbook section.
TASKS = {
 'family': [('yuvomi-owner', 'Yuvomi main admin and family profiles', None, None, 'family'),
            ('yuvomi-acceptance', 'Yuvomi daily use, backup and access', None, None, 'family')],
 'media': [
  ('qbit-owner', 'qBittorrent first login and recovery', None, None, 'qbit'),
  ('qbit-policy', 'Review connection and seeding policy', 'media_setup', 'preferences', 'qbit'),
  ('paths', 'Reconcile categories and library roots', 'media_setup', 'paths', 'media'),
  ('connections', 'Test/reconcile native media connections', 'media_setup', 'connections', 'media'),
  ('indexers', 'Personal indexer configuration', None, None, 'indexers'),
  ('sync', 'Verify indexers in Radarr and Sonarr', 'media_setup', 'verify-sync', 'indexers'),
  ('import', 'Review existing-library import', None, None, 'import'),
  ('jellyfin-owner', 'Create or authenticate the native Jellyfin owner', 'jellyfin_setup', 'bootstrap', 'jellyfin'),
  ('jellyfin-libraries', 'Register existing Jellyfin library paths', 'jellyfin_setup', 'libraries', 'jellyfin'),
  ('jellyfin-limit', 'Configure remote bitrate per stream', 'native_configuration', 'jellyfin', 'playback'),
  ('playback', 'Viewer permissions and physical playback acceptance', None, None, 'playback')],
 'storage': [('files', 'FileBrowser cleanup, OIDC and source access', None, None, 'files')],
 'monitoring': [('kuma-owner', 'Kuma database and owner', 'monitoring_setup', 'bootstrap', 'kuma'),
                ('kuma-monitors', 'Reconcile HTTP, DNS and TLS monitors', 'monitoring_setup', 'health', 'kuma'),
                ('notifications', 'Verified sender and alert delivery', None, None, 'icloud'),
                ('beszel', 'Host agent and actual host metrics', None, None, 'beszel')],
 'management': [('dashboard', 'Private dashboard and access tests', None, None, 'dashboard')],
 'automation': [('n8n', 'Native Community owner and disposable workflow', None, None, 'n8n')],
 'ai': [('ai', 'Explicit AI budget, native owner, OIDC and approved model', None, None, 'ai')],
}


def steps(selected, profiles=''):
    result = [task for stack, tasks in TASKS.items() if stack in selected for task in tasks]
    if 'management' in selected and 'admin' in profiles.split(','):
        index = next(i for i, row in enumerate(result) if row[0] == 'dashboard')
        result.insert(index + 1, ('private-admin', 'Dockge administration and recovery', None, None, 'dockge'))
    if 'media' in selected and 'bazarr' in profiles.split(','):
        index = next(i for i, row in enumerate(result) if row[0] == 'jellyfin-owner')
        result[index:index] = [('bazarr', 'Connect Bazarr and create language profile', 'native_configuration', 'bazarr', 'bazarr'),
                               ('subtitles', 'Provider and subtitle acceptance', None, None, 'bazarr')]
    return result + ([('acceptance', 'Record per-application evidence before publication', None, None, 'acceptance')] if result else [])


def instructions(section, config):
    text = (h.ROOT / 'docs/manual-steps.md').read_text()
    parts = text.split('\n## ')
    found = [part.partition('\n')[2] for part in parts[1:] if part.partition('\n')[0].split(' ', 1)[0] == section]
    h.require(len(found) == 1, 'Missing manual procedure: ' + section)
    layout = h.media_layout(config)
    paths = {'/data/' + default: '/data/' + layout[key] for key, default in h.DEFAULT_LAYOUT.items()}
    result = re.sub('|'.join(map(re.escape, paths)), lambda match: paths[match.group()], found[0])
    for key in ('DOMAIN', 'LAN_IP', 'LAN_CIDR', 'APPDATA_ROOT', 'SECRETS_ROOT', 'RUNTIME_ROOT'):
        if key in config: result = re.sub(r'\b' + key + r'\b', lambda match: config[key], result)
    return result
