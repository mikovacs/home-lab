#!/usr/bin/env python3
"""Resumable interactive HomeLab installer. Host data stays outside release source."""
import argparse
import getpass
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys

import homelab as h
import installer_ui
import onboarding
from installer_api import (APIError, JsonAPI, AdGuardAPI, adguard, authentik, cloudflare, create_local_tunnel,
                           ensure_dns, validate_tunnel_credentials,
                           verify_local_tunnel, wait_for_identity, zone_for_domain)

REMOTE = {name: route.stack for name, route in h.TUNNEL_ROUTES.items()}
APP_STACKS = ('media', 'storage', 'monitoring', 'management', 'automation', 'family', 'ai', 'remote-access')


STAGES = [
    ('settings', 'Host settings and external configuration', 'settings'),
    ('bootstrap', 'Install Debian/Docker prerequisites', 'bootstrap'),
    ('storage', 'Verify/mount storage and choose media IDs', 'storage'),
    ('setup', 'Prepare fresh users, folders, keys and networks', 'setup'),
    ('credentials', 'Configure Cloudflare DNS and initial admin credentials', 'credentials'),
    ('foundation', 'Validate and start infrastructure + identity', 'foundation'),
    ('identity', 'Provision SSO policies and finish MFA/DNS locally', 'identity'),
    ('applications', 'Choose/start applications and guide native setup', 'applications'),
    ('tunnel-credentials', 'Create/import a LOCALLY managed Cloudflare Tunnel', 'tunnel_credentials'),
    ('remote', 'Choose local ingress allowlist and publish exact DNS names', 'remote'),
    ('operations', 'Backup, timers, boot services and firewall', 'operations'),
    ('update', 'Check/review a stable GitHub release update', 'update'),
]

class Back(Exception):
    pass


def prompt(label, default='', validate=None):
    while True:
        value = input(label + (f' [{default}]' if default != '' else '') + ': ').strip()
        if value.lower() in ('back', 'cancel'):
            raise Back()
        value = value or str(default)
        if validate is None or validate(value):
            return value
        print('Invalid value. Try again, or type back to return to the menu.')


def yes(label, default=False):
    return prompt(label + ' (yes/no)', 'yes' if default else 'no',
                  lambda x: x.lower() in ('yes', 'no')).lower() == 'yes'


def secret(label, existing=None):
    if existing and existing.exists():
        print(label + ': existing protected credential retained.')
        return existing.read_text().strip()
    value = getpass.getpass(label + ' (hidden; blank cancels): ')
    if not value:
        raise Back()
    h.require('\n' not in value and '\r' not in value, 'Credentials cannot contain line breaks')
    return value


def new_password(label):
    while True:
        first = secret(label)
        second = getpass.getpass('Repeat password: ')
        if len(first) >= 14 and first.strip() and first == second:
            return first
        print('Use at least 14 characters and enter the same password twice.')


def hash_authentik_password(c, password):
    h.require(len(password) >= 14 and '\n' not in password and '\r' not in password, 'Use at least 14 characters, without line breaks')
    # Both the image entrypoint and manage.py wait for PostgreSQL, which is not
    # running during credential setup. Load only the pinned image's hash policy.
    script = ('import os; os.environ["DJANGO_SETTINGS_MODULE"] = "authentik.root.settings"; '
              'from django.contrib.auth.hashers import make_password; print(make_password(input()))')
    output = h.compose(c, 'identity', 'run', '--rm', '--no-deps', '-T', '--entrypoint', 'python',
                       'server', '-c', script,
                       capture=True, stdin_text=password + '\n')
    hashes = [line.strip() for line in output.splitlines()
              if line.strip().startswith(('pbkdf2_sha256$', 'argon2$', 'bcrypt_sha256$', 'scrypt$'))]
    h.require(len(hashes) == 1 and "'" not in hashes[0], 'Yuvomied Authentik image did not produce one supported password hash')
    return hashes[0]


def selected_apps(value):
    if value.strip().lower() == 'none': return []
    names = [x.strip() for x in value.split(',') if x.strip()]
    h.require(len(names) == len(set(names)) and set(names) <= set(REMOTE),
              'Select only listed remote application names; private administration/media streaming are prohibited.')
    h.require(not (set(names) - {'auth', 'hooks'}) or 'auth' in names,
              'Include auth so remote users can reach the identity provider.')
    return names


def choose_disks(c):
    roles = h.system_roles(c)
    if roles:
        uuid = h.run(['findmnt', '--noheadings', '--output', 'UUID', '--mountpoint', '/'], capture=True).strip()
        h.require(re.fullmatch(r'[A-Za-z0-9-]+', uuid), 'Cannot identify the Debian root filesystem UUID')
        for role in roles:
            c[role + '_UUID'] = uuid
        if 'MEDIA' in roles:
            return
    devices = []
    if h.shutil.which('lsblk'):
        raw = h.run(['lsblk', '--json', '--list', '--output',
                     'PATH,SIZE,FSTYPE,UUID,MOUNTPOINTS'], capture=True)
        devices = [row for row in json.loads(raw)['blockdevices']
                   if row['fstype'] == 'ext4' and row['uuid']
                   and not any(m == '/' or (m and not m.startswith(('/mnt/', '/srv/', '/media/')))
                               for m in row['mountpoints'] or [])]
    for index, device in enumerate(devices, 1):
        print(f"{index}. {device['path']}  {device['size']}  UUID={device['uuid']}")
    for key, role in [('DATA_UUID', 'application data disk (files, AI models and default backups)'),
                      ('MEDIA_UUID', 'media libraries and downloads disk')]:
        if key.split('_')[0] in roles:
            continue
        options = {str(n): row['uuid'] for n, row in enumerate(devices, 1)}
        value = prompt(key + ' - ' + role + ': device number or filesystem UUID',
                       '' if c[key] == 'SET_ME' else c[key],
                       lambda x: x in options or bool(re.fullmatch(r'[A-Za-z0-9-]+', x)) and x != 'SET_ME')
        c[key] = options.get(value, value)
    h.require(c['DATA_UUID'] != c['MEDIA_UUID'], 'Use different media and secondary-data UUIDs')


def configure_media_layout(c):
    root = h.storage_root(c, 'MEDIA', media=True)
    mode = prompt('Media layout: reuse existing libraries or set up new directories (existing/new)',
                  'new' if 'MEDIA' in h.system_roles(c) and not any(root.iterdir()) else 'existing',
                  lambda x: x in ('existing', 'new'))
    print('Choose folders relative to', root, '(examples: Movies, Library/TV Shows).')
    for key, default in h.DEFAULT_LAYOUT.items():
        c[key] = prompt(key, c.get(key, default))
    dirs = h.required_dirs(c)
    missing = []
    for rel in dirs:
        current = root
        for part in Path(rel).parts:
            current = current / part
            if current in missing:
                continue
            h.require(current.resolve() == current, 'Redirected path: ' + str(current))
            if current.exists():
                h.require(current.is_dir() and current.stat().st_dev == root.stat().st_dev,
                          'Invalid or cross-filesystem folder: ' + str(current))
            else:
                missing.append(current)
    if mode == 'existing':
        h.require(all((root / rel).is_dir() for rel in dirs[:2]),
                  'Existing movie and TV directories must both exist. Review their names.')
    return missing


def save_environment(path, values):
    h.require(path.is_absolute() and path.resolve() == path, 'Host environment path cannot be symlinked')
    for key, value in values.items():
        h.require(re.fullmatch(r'[A-Z][A-Z0-9_]*', key) and isinstance(value, str)
                  and not any(c in value for c in ('\n', '\r', '$', '`', '"', "'", '\\')),
                  'Invalid unquoted setting: ' + key)
    h.validate_paths(values)
    previous = h.read_env(path) if path.exists() else {}
    roots = {values['RUNTIME_ROOT'], previous.get('RUNTIME_ROOT', values['RUNTIME_ROOT'])}
    for root in roots:
        marker = Path(root) / 'install-state.json'
        if not marker.exists(): continue
        identity = json.loads(marker.read_text()).get('identity', {})
        h.require(identity and h.system_roles(values) == h.system_roles(identity) and
                  all(values.get(k) == v for k, v in identity.items()),
                  'Prepared storage/service identity cannot be changed in the wizard; review migration separately.')
        h.require(not previous or all(values.get(k) == previous.get(k)
                  for k in ('DOMAIN', 'LAN_IP', 'LAN_CIDR', 'LAN_INTERFACE')),
                  'Prepared network/domain changes require a separate DNS, identity and route migration; settings retained.')
    h.atomic(path, '\n'.join(k + '=' + v for k, v in values.items()) + '\n', 0o600)


def tls_origin(c, host):
    # Verify the real hostname against the local origin; public DNS need not exist yet.
    context = ssl.create_default_context()
    with socket.create_connection((c['LAN_IP'], 443), timeout=15) as raw:
        with context.wrap_socket(raw, server_hostname=host) as connection:
            path = '/webhook/__homelab_probe__' if host == 'hooks.' + c['DOMAIN'] else '/'
            # Probe the browser route: some apps return 404 for HEAD but serve GET.
            connection.sendall(('GET ' + path + ' HTTP/1.1\r\nHost: ' + host + '\r\nConnection: close\r\n\r\n').encode())
            with http.client.HTTPResponse(connection) as response:
                try:
                    response.begin()
                except http.client.HTTPException:
                    raise h.SafetyError(f'Invalid HTTP response from origin {host}; publication stopped.') from None
                status = response.status
                # Do not follow redirects or download the application response body.
    h.require(status in (200, 204, 301, 302, 303, 307, 308, 401, 403)
              or host == 'hooks.' + c['DOMAIN'] and status == 404,
              f'Origin is not ready for {host} (HTTP {status}); check service, TLS and local routing before publishing.')


class Wizard:
    def __init__(self, state_dir):
        self.directory = state_dir
        self.file = state_dir / 'wizard.json'
        self.environment = state_dir / 'host.env'
        h.require(not self.file.is_symlink(), 'Wizard state cannot be a symlink')
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {'completed': [], 'selected': []}
        os.environ['HOMELAB_ENV_FILE'] = str(self.environment)

    def mark(self, step):
        self.last_completion = step
        self.state['completed'] = sorted(set(self.state.get('completed', []) + [step]))
        h.atomic(self.file, json.dumps(self.state, indent=2) + '\n', 0o600)

    def invalidate(self, *apps):
        for app in apps: onboarding.record(self.state, app, 'configured', False)
        self.save()

    def c(self):
        return h.config()

    def require_step(self, *steps):
        for step in steps:
            h.require(step in self.state.get('completed', []), 'Complete step ' + step + ' first.')

    def controller(self, action, *args):
        h.run([sys.executable, h.ROOT / 'scripts/lib/homelab.py', action, *args])

    def settings(self):
        print('\nHost settings. Values are saved outside Git; use back to cancel this form.')
        print('Read-only discovery for this form (keep device serials private):')
        for command in (['ip', '-brief', 'address'], ['ip', 'route'],
                        ['lsblk', '-o', 'NAME,MODEL,SERIAL,SIZE,FSTYPE,UUID,MOUNTPOINTS']):
            if h.shutil.which(command[0]):
                h.run(command)
            else:
                print(command[0] + ' is unavailable; bootstrap can install it before you return.')
        c = h.read_env(h.ROOT / '.env.example')
        if self.environment.exists(): c.update(h.read_env(self.environment))
        c.update(REPO_ROOT=str(h.ROOT), HOMELAB_CONFIG_DIR=str(self.directory))
        c['DOMAIN'] = prompt('Service domain (example: lab.yourdomain.tld)',
                            '' if c['DOMAIN'] == 'example.com' else c['DOMAIN'],
                            lambda x: bool(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', x)) and '.' in x and x != 'example.com')
        def ipv4(value):
            try:
                address = ipaddress.ip_address(value)
                return address.version == 4 and address.is_private and not address.is_loopback and not address.is_link_local
            except ValueError: return False
        c['LAN_IP'] = prompt('Reserved server LAN IPv4', '' if c['LAN_IP'] == '192.0.2.10' else c['LAN_IP'], ipv4)
        c['LAN_INTERFACE'] = prompt('LAN interface (see ip -brief address)',
                                   '' if c['LAN_INTERFACE'] == 'SET_ME' else c['LAN_INTERFACE'],
                                   lambda x: bool(re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', x)))
        while True:
            try:
                c['LAN_CIDR'] = str(ipaddress.IPv4Network(prompt('Actual LAN CIDR', '' if c['LAN_CIDR'] == '192.0.2.0/24' else c['LAN_CIDR'])))
                h.require(ipaddress.ip_address(c['LAN_IP']) in ipaddress.ip_network(c['LAN_CIDR']), 'Server IP must belong to LAN CIDR')
                break
            except ValueError: print('Use an IPv4 network CIDR, such as 192.168.1.0/24.')
        c['ADMIN_CIDRS'] = prompt('Private administration source CIDRs', c['LAN_CIDR'])
        ranges = [ipaddress.ip_network(x) for x in c['ADMIN_CIDRS'].split(',')]
        h.require(all(x.prefixlen > 0 for x in ranges), 'Default-route administration allowlists are forbidden')
        c['ACME_EMAIL'] = prompt('Certificate contact email', '' if c['ACME_EMAIL'] == 'admin@example.com' else c['ACME_EMAIL'],
                                 lambda x: bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', x)))
        c['ACME_SERVER'] = 'https://acme-v02.api.letsencrypt.org/directory'
        print('Production DNS-01 certificates will be requested after credentials are verified. No inbound router forwarding is needed.')
        timezone_root = Path('/usr/share/zoneinfo')
        local_zone = Path('/etc/localtime').resolve()
        timezone = c['TZ'] if self.environment.exists() else (
            str(local_zone.relative_to(timezone_root)) if local_zone.is_relative_to(timezone_root) else 'UTC')
        c['TZ'] = prompt('Application time zone (for example UTC or Europe/Budapest)', timezone,
                         lambda value: bool(re.fullmatch(r'[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*', value))
                         and (timezone_root / value).is_file())
        previous_data = c['DATA_ROOT']
        print('single: Debian, data and media on one disk; external-media: Debian and data together, '
              'media on another filesystem; separate: distinct data and media filesystems.')
        old_roles = h.system_roles(c)
        c['STORAGE_LAYOUT'] = prompt('Storage layout: single, external-media or separate',
                                     c.get('STORAGE_LAYOUT', 'separate') if self.environment.exists() else 'single',
                                     lambda x: x in ('single', 'external-media', 'separate'))
        for role in ('DATA', 'MEDIA'):
            if role in h.system_roles(c) and role not in old_roles:
                c[role + '_ROOT'] = '/srv/homelab/' + role.lower()
            elif role in old_roles and role not in h.system_roles(c):
                c[role + '_ROOT'] = '/mnt/homelab-' + role.lower()

        for key in ('APPDATA_ROOT', 'SECRETS_ROOT', 'RUNTIME_ROOT', 'DATA_ROOT', 'MEDIA_ROOT'):
            c[key] = prompt(key, c[key])
        if c['RESTIC_REPOSITORY'] == previous_data + '/backups/restic':
            c['RESTIC_REPOSITORY'] = c['DATA_ROOT'] + '/backups/restic'
        choose_disks(c)
        c['ADMIN_SSH_USER'] = prompt('Existing non-root SSH administrator', os.environ.get('SUDO_USER', ''),
                                     lambda x: bool(re.fullmatch(r'[a-z_][a-z0-9_-]*', x)) and x != 'root')
        import pwd
        try:
            administrator = pwd.getpwnam(c['ADMIN_SSH_USER'])
        except KeyError:
            raise h.SafetyError('Create the non-root OS administrator and verify key-based SSH before continuing.') from None
        h.require(administrator.pw_uid > 0, 'SSH administrator must be non-root')
        c['ADMIN_SSH_HOST'] = c['LAN_IP']
        # First-run remote exposure remains off; revisiting settings does not silently reopen it.
        if not self.environment.exists():
            c.update(IDENTITY_READY='no', REMOTE_READY='no', REMOTE_APPS='', FILES_INSPECT_ONLY='true')
        save_environment(self.environment, c)
        self.mark('settings')
        print('Saved host.env with mode 0600. No tracked source files changed.')

    def bootstrap(self):
        print('\nInstall Debian host tools, Docker Engine/Compose, security updates and time sync. No disks or application containers are changed.')
        h.run([h.ROOT / 'scripts/bootstrap.sh', '--dry-run'])
        if yes('Install these prerequisites now?'):
            h.run([h.ROOT / 'scripts/bootstrap.sh'])
            self.mark('bootstrap')

    def storage(self):
        self.require_step('settings', 'bootstrap')
        c = self.c()
        h.run(['lsblk', '-o', 'NAME,MODEL,SERIAL,SIZE,FSTYPE,UUID,MOUNTPOINTS'])
        h.mount_storage(c, dry=True)
        print('Data UUID:', c['DATA_UUID'], '->', c['DATA_ROOT'])
        print('Retained media UUID:', c['MEDIA_UUID'], '->', c['MEDIA_ROOT'])
        entered = prompt('To apply these storage assignments, type the displayed MEDIA UUID (back cancels)')
        h.require(entered == c['MEDIA_UUID'], 'Confirmation did not match; no storage changes made')
        h.mount_storage(c, confirmed=True)
        h.configure_storage(c, confirmed=True)
        before = h.media_layout(c)
        missing = configure_media_layout(c)
        prepared = (Path(c['RUNTIME_ROOT']) / 'install-state.json').exists()
        h.require(not prepared or before == h.media_layout(c),
                  'Prepared media paths require a separate migration')
        movie = Path(c['MEDIA_ROOT']) / c['MOVIES_DIR']
        info = movie.stat() if movie.is_dir() else Path(c['MEDIA_ROOT']).stat()
        print('Observed movie directory or filesystem root UID/GID:', info.st_uid, info.st_gid)
        for key, observed in [('PUID', info.st_uid), ('PGID', info.st_gid)]:
            c[key] = prompt('Media service ' + key, c[key] if prepared or not observed else str(observed),
                            lambda x: x.isdigit() and int(x) > 0)
        if missing:
            print('Missing directories:', *(str(path) for path in missing), sep='\n  ')
            h.require(not prepared and yes('Create only the listed missing directories on the verified media disk?'),
                      'Directory creation skipped. Check the names and retry.')
            root = h.storage_root(c, 'MEDIA', media=True)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            root_fd = os.open(root, flags)
            try:
                expected = (Path('/dev/disk/by-uuid') / c['MEDIA_UUID']).stat().st_rdev
                h.require(os.fstat(root_fd).st_dev == expected, 'Media mount changed')
                for path in missing:
                    parent = os.dup(root_fd)
                    try:
                        for part in path.parent.relative_to(root).parts:
                            child = os.open(part, flags, dir_fd=parent)
                            os.close(parent)
                            parent = child
                            h.require(os.fstat(parent).st_dev == expected, 'Cross-filesystem media parent')
                        os.mkdir(path.name, mode=0o750, dir_fd=parent)
                        folder = os.open(path.name, flags, dir_fd=parent)
                        try:
                            h.require(os.fstat(folder).st_dev == expected, 'Media folder changed')
                            os.fchown(folder, int(c['PUID']), int(c['PGID']))
                        finally:
                            os.close(folder)
                    finally:
                        os.close(parent)
            finally:
                os.close(root_fd)
        h.check_media(c)
        save_environment(self.environment, c)
        self.mark('storage')

    def setup(self):
        self.require_step('storage')
        self.controller('setup', '--dry-run')
        if yes('Create missing host identities, folders, encrypted-backup keys and Docker networks (no app startup)?'):
            self.controller('setup')
            self.mark('setup')

    def credentials(self):
        self.require_step('setup')
        c = self.c(); root = Path(c['SECRETS_ROOT'])
        print('\nCloudflare DNS token: Zone DNS Edit + Zone Read, restricted to your zone. The token is hidden and stored only in secrets.')
        dns = secret('Cloudflare DNS API token', root / 'cloudflare-dns-token')
        zone_name = prompt('Cloudflare zone name (registered domain, not necessarily the service subdomain)',
                           self.state.get('cloudflare', {}).get('zone_name', ''))
        zone = zone_for_domain(cloudflare(dns), zone_name, c['DOMAIN'])
        h.atomic(root / 'cloudflare-dns-token', dns + '\n', 0o600)
        self.state['cloudflare'] = {'zone_name': zone_name, 'zone_id': zone['id'], 'account_id': zone['account']['id']}
        basic = root / 'admin-htpasswd'
        if not basic.exists():
            username = prompt('Private dashboard login name', 'homelab-admin', lambda x: bool(re.fullmatch(r'[a-zA-Z0-9_-]+', x)))
            password = new_password('Private dashboard password')
            hashed = h.run(['htpasswd', '-niB', username], capture=True, input=password + '\n')
            h.require(hashed.startswith(username + ':$2'), 'htpasswd did not return a bcrypt entry')
            h.atomic(basic, hashed, 0o600)
        bootstrap = root / 'authentik-bootstrap.env'
        if not bootstrap.read_text().strip():
            h.require(not (Path(c['APPDATA_ROOT']) / 'authentik-postgres/PG_VERSION').exists(),
                      'Authentik is already initialized. Use its existing administrator/API token; bootstrap will not reset it.')
            password = new_password('New Authentik akadmin password')
            token = h.secrets.token_hex(32)
            print('Generating the password hash with the pinned Authentik image (one-off command, no server/worker startup).')
            hashed = hash_authentik_password(c, password)
            h.atomic(bootstrap, "AUTHENTIK_BOOTSTRAP_PASSWORD_HASH='" + hashed + "'\nAUTHENTIK_BOOTSTRAP_TOKEN=" + token
                     + '\nAUTHENTIK_BOOTSTRAP_EMAIL=' + c['ACME_EMAIL'] + '\n', 0o600)
        adguard_file = root / 'adguard-admin.json'
        if not adguard_file.exists():
            username = prompt('New AdGuard administrator login', 'homelab-admin', lambda x: bool(re.fullmatch(r'[a-zA-Z0-9_-]+', x)))
            password = new_password('New AdGuard native administrator password')
            upstreams = [x.strip() for x in prompt('AdGuard DNS upstreams (comma-separated)', 'https://cloudflare-dns.com/dns-query').split(',') if x.strip()]
            h.require(upstreams, 'At least one DNS upstream is required')
            h.atomic(adguard_file, json.dumps({'username': username, 'password': password, 'upstreams': upstreams}) + '\n', 0o600)
        print('Credentials saved privately. Authentik akadmin will initialize with your chosen password; its API token is never printed.')
        self.mark('credentials')

    def foundation(self):
        self.require_step('credentials')
        self.controller('check-install', '--stack', 'infrastructure')
        self.controller('check-install', '--stack', 'identity')
        if yes('Start Traefik, AdGuard and Authentik/PostgreSQL now?'):
            self.controller('deploy-foundation')
            self.mark('foundation')

    def identity(self):
        self.require_step('foundation')
        c = self.c()
        dns = json.loads((Path(c['SECRETS_ROOT']) / 'adguard-admin.json').read_text())
        if yes('Configure AdGuard native admin, chosen upstreams and exact split-DNS service names by local API?'):
            names = list(REMOTE) + ['jellyfin', 'traefik', 'adguard', 'monitor', 'docker', 'terminal']
            adguard(AdGuardAPI(dns['username'], dns['password']), dns['username'], dns['password'],
                    c['DOMAIN'], c['LAN_IP'], names, dns['upstreams'])
            self.mark('dns-provisioned')
        self.require_step('dns-provisioned')
        bootstrap = Path(c['SECRETS_ROOT']) / 'authentik-bootstrap.env'
        lines = dict(line.split('=', 1) for line in bootstrap.read_text().splitlines() if '=' in line)
        token = lines.get('AUTHENTIK_BOOTSTRAP_TOKEN') or secret('Existing Authentik administrator API token (session only)')
        api = JsonAPI('http://127.0.0.1:9000/api/v3', token)
        print('Waiting for local Authentik bootstrap; a failed request never publishes any routes.')
        wait_for_identity(api, progress=print)
        if yes('Create HomeLab groups, group-gated app providers, outpost links and required MFA enrollment?'):
            authentik(api, c['DOMAIN'], progress=print)
            self.mark('identity-provisioned')
        self.require_step('identity-provisioned')
        print('\nOpen https://auth.' + c['DOMAIN'] + ' locally; log in as akadmin with your chosen password.')
        print('Use tool u to create named users and choose their groups before native OIDC setup. Keep akadmin for recovery.')
        print('Enroll MFA on your device, save recovery codes offline, and test one allowed and one denied user.')
        print('AdGuard owner, upstreams and exact service rewrites were configured through its loopback API. Verify DNS from a LAN client.')
        print('Configure router DHCP DNS and split-DNS rewrites only after testing; SSH by numeric LAN IP must still work.')
        if yes('Have you completed MFA enrollment, policy tests and local AdGuard/DNS onboarding?'):
            c['IDENTITY_READY'] = 'yes'; save_environment(self.environment, c)
            self.controller('render')
            self.mark('identity')

    def applications(self):
        self.require_step('identity')
        selected = self.state.get('selected', [])
        print('The complete household includes Yuvomi, Ollama/Open WebUI, Bazarr, Dockge and ttyd.')
        print('For ttyd, prepare the dedicated SSH key and pinned known_hosts as described in docs/remote-access.md.')
        choices = prompt('Stacks to start (household for all, or comma-separated for maintenance: ' +
                         ','.join(APP_STACKS) + ')', ','.join(selected) or 'household')
        household = choices.strip() == 'household'
        names = list(APP_STACKS) if household else [x.strip() for x in choices.split(',') if x.strip()]
        h.require(len(names) == len(set(names)) and set(names) <= set(APP_STACKS), 'Choose only listed application stacks')
        c = self.c()
        for name in names: h.gates(c, name)
        profiles = 'bazarr,admin' if household else prompt(
            'Persistent Compose profiles (bazarr,admin; none disables both)', c.get('COMPOSE_PROFILES') or 'none')
        profiles = '' if profiles == 'none' else profiles
        h.configured_profiles({**c, 'COMPOSE_PROFILES': profiles})
        available = set(names) | set(self.state.get('selected', []))
        h.require('bazarr' not in profiles.split(',') or 'media' in available,
                  'Select the media stack for Bazarr')
        h.require('admin' not in profiles.split(',') or 'management' in available,
                  'Select the management stack for Dockge')
        print('Selected:', ', '.join(names) or '(none)', '| Profiles:', profiles or '(none)')
        if not yes('Start these stacks now?'): return
        c['COMPOSE_PROFILES'] = profiles
        save_environment(self.environment, c)
        if c['REMOTE_APPS']:
            print('Closing current remote routes during application changes; re-enable only after local onboarding.')
            self.state['desired_remote_apps'] = c['REMOTE_APPS'].split(',')
            c.update(REMOTE_APPS='', REMOTE_READY='no')
            save_environment(self.environment, c)
            self.controller('render')
            h.compose(c, 'infrastructure', '--profile', 'tunnel', 'stop', 'cloudflared')
        self.state['selected'] = sorted(set(self.state.get('selected', []) + names))
        for app in onboarding.selected(names, profiles):
            onboarding.record(self.state, app, 'started', False)
        self.state['native_stacks'] = sorted(set(self.state.get('native_stacks', [])) - set(names))
        self.state['completed'] = [x for x in self.state['completed'] if x not in ('native-accounts', 'applications')]
        self.state.pop('flow', None)
        self.mark('applications-changing')
        for name in names:
            if name == 'storage':
                self.files_bootstrap()
                self.controller('render')
            self.controller('deploy', '--stack', name)
            for app in onboarding.selected([name], profiles):
                onboarding.record(self.state, app, 'started')
            self.save()
        self.mark('applications')
        print('\nLocal application setup checklist:')
        print('Jellyfin: use j for native owner, existing libraries, viewer policy and LAN/proxy configuration; test playback through the local HTTPS route.')
        print('*arr/qBittorrent: native login/API keys, movies/tv categories, one /data parent and hardlinks; no automatic destructive cleanup.')
        print('File manager, Kuma, Beszel and n8n: complete native owner setup and choose permissions/notification credentials.')
        print('AI (if selected): use i for owner bootstrap/cleanup, persistent OIDC and explicitly approved model download/test; signup stays disabled.')
        print('These service-specific/browser/device steps are not claimed as completed by container startup.')
        print('Use menu a to record configuration, native API checks and manual acceptance per application.')

    def tailscale_setup(self):
        import tailscale_setup
        self.require_step('identity')
        c = self.c()
        print('Install/enroll Tailscale manually first. Tailnet route approval, grants and split DNS remain manual.')
        devices = prompt('Administrator Tailscale device /32 CIDRs, comma separated').replace(' ', '').split(',')
        reviewed = tailscale_setup.plan(c, devices)
        print('Advertise only:', reviewed.route, '| Source NAT: disabled | Accept tailnet DNS on server: disabled')
        print('ADMIN_CIDRS:', c['ADMIN_CIDRS'], '->', reviewed.admins)
        print('Persistent IPv4 forwarding will be enabled. Keep a LAN recovery session open.')
        if not yes('Apply these host settings and replace ADMIN_CIDRS with exactly the displayed LAN/device list?'): return
        c['ADMIN_CIDRS'] = tailscale_setup.apply(c, devices, reviewed)
        save_environment(self.environment, c)
        self.controller('render')
        self.mark('tailscale-host-configured')
        print('Apply the reviewed firewall in step 11, approve the /32 route and restricted grants/DNS in Tailscale, then test from another network.')

    def monitoring_setup(self, action=None):
        import kuma_setup
        c = self.c()
        h.require('monitoring' in self.state.get('selected', []), 'Select/adopt monitoring first')
        action = action or prompt('Kuma action: bootstrap, monitors, health, icloud or resend', 'health', lambda x: x in ('bootstrap', 'monitors', 'health', 'icloud', 'resend'))
        if action == 'bootstrap':
            print('Complete the native database selection first if Kuma shows it; existing owners are never reset.')
            username = prompt('Native Kuma owner username')
            password = new_password('Native Kuma owner password (same credentials for resume)')
            if yes('Create only a first owner explicitly requested by the native setup state, or verify the existing owner?'):
                self.invalidate('uptime-kuma')
                kuma_setup.API(c, username, password, bootstrap=True).snapshot()
                self.mark('kuma-owner-verified')
            return
        username = prompt('Existing Kuma native username')
        password = secret('Kuma password (session only)')
        otp = secret('Current Kuma MFA code') if yes('Is native Kuma MFA enabled?') else ''
        api = kuma_setup.API(c, username, password, otp)
        if action == 'health':
            catalog = kuma_setup.health_catalog(c, self.state.get('selected', []))
            for name, item in catalog.items(): print(name, item.get('url') or item['hostname'], item['type'])
            names = prompt('Health checks to create/reuse, comma separated', ','.join(catalog)).replace(' ', '').split(',')
            reviewed = kuma_setup.health_plan(api, catalog, names)
            print('Create:', [x['name'] for x in reviewed.missing], 'Reuse IDs:', reviewed.ids)
            if yes('Reconcile these internal HTTP/DNS and validated HTTPS certificate monitors?'):
                if reviewed.missing: self.invalidate('uptime-kuma')
                print('Monitor IDs:', kuma_setup.health_apply(api, catalog, names, reviewed))
                self.mark('kuma-health-configured')
                print('Readback proves configuration only. Observe heartbeats, certificate warnings and controlled failure/recovery.')
            return
        if action == 'monitors':
            print('Available internal TCP checks:', ', '.join(kuma_setup.PORTS))
            print('TCP availability does not prove native login, API correctness or application readiness.')
            names = prompt('Installed services to monitor, comma separated').replace(' ', '').split(',')
            reviewed = kuma_setup.plan(api, names)
            print('Create:', ', '.join(x['name'] for x in reviewed.missing) or '(none)', '| Reuse IDs:', reviewed.ids)
            if yes('Create only the reviewed missing monitors and verify their saved configuration?'):
                if reviewed.missing: self.invalidate('uptime-kuma')
                print('Monitor IDs:', kuma_setup.apply(api, names, reviewed)); self.mark('kuma-monitors-configured')
        else:
            inventory = api.snapshot()
            for row in inventory['monitors'].values(): print(row['id'], row['name'])
            selected = prompt('Monitor IDs that should receive this notification, comma separated',
                              validate=lambda x: bool(re.fullmatch(r'[0-9]+(?:,[0-9]+)*', x)))
            ids = list(dict.fromkeys(map(int, selected.split(','))))
            sender = prompt('Verified sender email')
            recipient = prompt('Explicit notification recipient email')
            if action == 'icloud':
                desired = kuma_setup.icloud(sender, recipient, prompt('Full iCloud SMTP login email'),
                                            secret('Apple app-specific password (stored in Kuma only)'))
            else:
                desired = kuma_setup.resend(sender, recipient, secret('Resend sending API key (stored in Kuma only)'))
            reviewed = kuma_setup.notification_plan(api, desired, ids)
            print('Test email:', sender, '->', recipient, '| Selected monitor IDs:', ids)
            if yes('Is the sender verified with the selected mail provider, and do you approve a test email and assigning only these monitors?'):
                self.invalidate('uptime-kuma')
                kuma_setup.notification_apply(api, desired, ids, reviewed)
                self.mark('kuma-notification-tested')
                print('Provider accepted the test. Verify inbox delivery and a selected monitor failure/recovery separately.')

    def host_agent(self):
        import beszel_agent
        c = self.c()
        h.require('monitoring' in self.state.get('selected', []), 'Select/adopt monitoring first')
        print('Download the official Beszel', beszel_agent.version(), 'Linux agent archive and its release checksum for this architecture.')
        archive = prompt('Absolute path to the reviewed local agent tar.gz')
        checksum = prompt('Official release SHA256 for that archive')
        beszel_agent.archive_binary(archive, checksum)
        key = secret('Hub-generated SSH public key (session input)')
        token = secret('Hub-generated agent token')
        print('Install a dedicated non-login agent, private files and socket-only systemd unit. Docker monitoring stays disabled.')
        if not yes('Install these reviewed host-agent files without starting or restarting services?'): return
        self.invalidate('beszel')
        beszel_agent.install(c, archive, checksum, key, token)
        self.mark('beszel-agent-installed')
        if yes('Enable/start the agent now and inspect its systemd status?'):
            h.run(['systemctl', 'enable', '--now', 'homelab-beszel-agent.service'])
            h.run(['systemctl', 'is-active', 'homelab-beszel-agent.service'])
            print('Add/verify the hub system using /beszel_socket/agent/beszel.sock. Check actual host metrics and repeat after reboot.')

    def ai_setup(self, action=None):
        import ai_setup
        c = self.c()
        h.require('ai' in self.state.get('selected', []), 'AI must be explicitly selected/adopted first')
        action = action or prompt('AI action: budget, bootstrap, cleanup, oidc, model', validate=lambda x: x in ('budget', 'bootstrap', 'cleanup', 'oidc', 'model'))
        if action == 'budget':
            memory = prompt('Ollama memory limit in MiB', '2048', lambda x: x.isdigit() and 512 <= int(x) <= 65536)
            webui = prompt('WebUI memory limit in MiB', '1024', lambda x: x.isdigit() and 512 <= int(x) <= 16384)
            cpus = prompt('Ollama CPU limit', '1', lambda x: bool(re.fullmatch(r'[1-9][0-9]?(?:\.[0-9])?', x)))
            if yes('Save this resource budget for the next explicit AI deployment?'):
                c.update(AI_MEMORY=memory + 'm', WEBUI_MEMORY=webui + 'm', AI_CPUS=cpus)
                save_environment(self.environment, c)
            return
        if action == 'oidc':
            import native_oidc
            import webui_setup
            h.gates(c, 'ai')
            path = Path(c['SECRETS_ROOT']) / 'ai-oidc.json'
            h.require(path.is_file(), 'Provision the restricted native AI provider with o first')
            client = native_oidc.credentials(path)
            api = webui_setup.API(c, secret('Existing WebUI administrator bearer token (session only)'))
            reviewed = webui_setup.plan(api, c['DOMAIN'], client)
            print('Enable persistent native OIDC; retain password recovery, forbid email account merging and keep new users pending.')
            if yes('Apply the reviewed native OAuth settings and verify readback?'):
                self.invalidate('open-webui')
                webui_setup.apply(api, c['DOMAIN'], client, reviewed)
                self.mark('webui-oidc-configured')
                print('Test fresh allowed/denied logins. Approve each pending account manually; keep the native owner separate.')
            return
        if action == 'bootstrap':
            email = prompt('First WebUI owner email')
            password = new_password('First WebUI owner password')
            if yes('Bootstrap only an empty WebUI and recreate its service locally?'):
                self.invalidate('open-webui')
                ai_setup.bootstrap(c, email, password)
                self.mark('webui-bootstrap-started')
                print('Verify native login before cleanup. Temporary credentials remain protected outside source.')
        elif action == 'cleanup':
            if yes('Have you verified native owner login? Remove managed temporary credentials and recreate WebUI?'):
                self.invalidate('open-webui')
                ai_setup.cleanup(c); self.mark('webui-bootstrap-removed')
        else:
            name = prompt('Reviewed model name with explicit tag')
            print('Review the model license, download size and host headroom first. Model data stays on the verified data mount.')
            download = yes('Explicitly approve downloading this model (no tests download automatically)?')
            if yes('Run the installed-model check and harmless inference test now?'):
                ai_setup.model(c, name, download=download); self.mark('ai-model-tested')

    def email_setup(self):
        import mail_setup
        username = prompt('Full iCloud SMTP login address (usually your @icloud.com address)')
        sender = prompt('Existing verified iCloud custom-domain sender address')
        password = secret('Apple app-specific password (never your Apple account password)')
        mail_setup.settings(username, sender, password)
        print('SMTP: smtp.mail.me.com:587 with STARTTLS | Login:', username, '| From:', sender)
        if yes('Save these private Authentik mail settings? This does not send mail or restart services.'):
            mail_setup.save(self.c(), username, sender, password)
            print('Recreate identity explicitly, then run the Authentik test_email command from docs/email.md and verify delivery.')

    def identity_users(self):
        import identity_users
        self.require_step('identity-provisioned')
        api = JsonAPI('http://127.0.0.1:9000/api/v3', secret('Authentik administrator API token (session only)'))
        for name, description in identity_users.GROUPS.items(): print(name + ': ' + description)
        print('Repeat this tool for each user. Selected managed groups replace the previous selection; other groups are retained.')
        print('Radarr native OIDC still permits one selected email (o > radarr). Yuvomi household roles and Files scopes are separate.')
        username = prompt('Exact username to create or update')
        email = prompt('Exact user email')
        groups = [x.strip() for x in prompt('Managed groups, comma separated (none to remove all managed access)').split(',') if x.strip()]
        if groups == ['none']: groups = []
        reviewed = identity_users.plan(api, username, email, groups)
        print('User:', username, '| Email:', email, '| Selected groups:', reviewed.groups)
        print('Group IDs before:', reviewed.before.get('groups', []), '| after:', reviewed.after)
        pending = not reviewed.before or reviewed.before.get('attributes', {}).get(identity_users.MARKER) is True
        password = new_password('Initial password (retain the same password for resume)') if pending else None
        if yes('Apply this exact user and group selection?'):
            identity_users.apply(api, reviewed, password)
            self.mark('named-users-configured')
            print('Verified identity settings. Enroll MFA and test fresh allowed/denied logins; existing app sessions may remain active.')

    def native_identity(self, app=None):
        import native_oidc
        self.require_step('identity')
        c = self.c()
        app = app or prompt('Native OIDC application: files, radarr, ai, yuvomi', validate=lambda x: x in native_oidc.APPS)
        api = JsonAPI('http://127.0.0.1:9000/api/v3', secret('Authentik administrator API token (session only)'))
        for row in api.listing('/crypto/certificatekeypairs/'):
            print('Signing key:', row['pk'], row.get('name', ''))
        signing_key = prompt('Existing signing key ID')
        username = prompt('Exact active Radarr username') if app == 'radarr' else ''
        email = prompt('Exact active Radarr user email') if app == 'radarr' else ''
        reviewed = native_oidc.plan(api, c['DOMAIN'], app, signing_key, email, username)
        print('Native application:', reviewed.slug)
        for uri in reviewed.desired['redirect_uris']: print(uri['redirect_uri_type'] + ':', uri['url'])
        print('Allowed principal IDs:', reviewed.principals)
        if app == 'yuvomi':
            import radarr_proxy
            if not c.get('TRAEFIK_PROXY_IP'):
                if (Path(c['APPDATA_ROOT']) / 'radarr/config.xml').exists():
                    address = radarr_proxy.inspect(c)['address']
                else:
                    address = radarr_proxy.inspect_proxy(c)
                print('Observed managed Traefik IPv4:', address)
                if not yes('Record this address for the managed Traefik and media overrides?'): return
                c['TRAEFIK_PROXY_IP'] = address
                print('Recreate infrastructure with the managed controller before starting Yuvomi.')
        path = Path(c['SECRETS_ROOT']) / (app + '-oidc.json')
        source = path if path.exists() else path.with_name(path.name + '.pending')
        if reviewed.provider and not source.exists():
            client = {'clientId': reviewed.provider['client_id'],
                      'clientSecret': secret('Existing native provider client secret (retained; never rotated)')}
        else:
            client = native_oidc.credentials(source)
        question = 'Create/reuse this confidential provider and restricted bindings, keeping ForwardAuth unchanged?'
        if not yes(question): return
        target = {'files': 'files', 'radarr': 'radarr', 'ai': 'open-webui', 'yuvomi': 'yuvomi'}[app]
        onboarding.record(self.state, target, 'configured', False); self.save()
        issuer = native_oidc.apply(api, c['DOMAIN'], app, signing_key, email, reviewed, path, client, username)
        print('Protected native credentials saved. Issuer:', issuer)
        if app == 'yuvomi':
            secret_file = path.with_name('yuvomi-client-secret')
            h.atomic(secret_file, client['clientSecret'] + '\n', 0o600)
            os.chown(secret_file, 1000, 1000)
            c['YUVOMI_OIDC_CLIENT_ID'] = client['clientId']
            save_environment(self.environment, c)
        elif app == 'files':
            self.controller('render')
            print('Redeploy storage to load native OIDC, then test recovery login and actual folder permissions.')
        elif app == 'radarr':
            print('Native Radarr settings can now be reviewed; r must already have pinned/recreated the actual proxy.')
            if yes('Review native Radarr OIDC activation now?'):
                import radarr_oidc
                import radarr_proxy
                from media_setup import LocalAPI
                observed = radarr_proxy.inspect(c)
                h.require(observed['address'] == c.get('TRAEFIK_PROXY_IP'), 'Actual proxy differs from the recorded address')
                native = LocalAPI(c, 'radarr')
                activation = radarr_oidc.plan(native, c, client, email)
                print('Native fields to change:', ', '.join(activation.changes) or '(none)')
                print('Authority:', activation.after['oidcAuthority'], 'allowed user:', email)
                if yes('Verify TLS discovery, preserve a protected recovery snapshot and apply required native OIDC?'):
                    radarr_oidc.apply(native, c, client, email, activation)
                    self.mark('radarr-native-settings')
                    print('Recreate Radarr with the managed controller, then test fresh local/tunnel login and logout. Browser acceptance remains pending.')
        else:
            print('Enter the protected client settings into the native application as documented; keep recovery access.')
        print('Fresh login/logout and denied-user checks are still required. No application was restarted.')
        self.mark(app + '-native-provider')

    def files_bootstrap(self):
        import files_setup
        c = self.c()
        if files_setup.bootstrap_credentials(c):
            print('Retaining protected FileBrowser bootstrap credentials for resume.')
            return
        if (Path(c['APPDATA_ROOT']) / 'files/database.sqlite').exists(): return
        print('Fresh FileBrowser: supply a recovery owner before first startup to avoid a password generated in container logs.')
        name = prompt('FileBrowser native recovery owner name', 'admin')
        password = new_password('FileBrowser native recovery password')
        if not yes('Store protected initial credentials and use them only for first native owner creation?'): raise Back()
        files_setup.prepare_bootstrap(c, name, password)

    def files_setup(self, action=None):
        import files_setup
        c = self.c()
        h.require('storage' in self.state.get('selected', []), 'Select/adopt storage first')
        h.storage_root(c, 'DATA')
        action = action or prompt('FileBrowser: scopes, cleanup or media', 'scopes', lambda x: x in ('scopes', 'cleanup', 'media'))
        if action == 'media':
            h.check_media(c)
            print('Add read-only Media and Downloads sources. Native Files administrators see all configured sources.')
            print('Normal users receive no new source grants. Existing manually granted scopes must be reviewed separately.')
            print('Storage will require both verified mounts. No host files, ownership or permissions are changed.')
            if yes('Enable these read-only sources and persist the additional storage mount dependency?'):
                self.invalidate('files')
                c['FILES_MEDIA_READONLY'] = 'yes'; save_environment(self.environment, c)
                self.controller('render')
                h.run([sys.executable, str(h.ROOT / 'scripts/lib/install_systemd.py')])
                print('Recreate storage explicitly, then test admin visibility and normal-user denial before recording acceptance.')
            return
        if action == 'cleanup':
            api = files_setup.FilesAPI(c)
            files_setup.verify_bootstrap(c, api)
            if yes('Native owner verified. Remove temporary bootstrap credentials, render and recreate storage? Keep the password in your password manager.'):
                self.invalidate('files')
                pending = files_setup.bootstrap_path(c)
                verified = pending.with_suffix('.verified')
                if pending.exists(): pending.rename(verified)
                self.controller('render')
                self.controller('deploy', '--stack', 'storage')
                verified.unlink()
                self.mark('files-bootstrap-cleaned')
            return
        username = prompt('Existing non-admin FileBrowser username (sign in with OIDC first if needed)')
        source = prompt('Only source to grant: Personal or Shared', validate=lambda x: x in files_setup.SOURCES)
        scope = prompt('Existing source-relative folder, starting with /')
        files_setup.scope_path(c, source, scope)
        writable = c.get('FILES_INSPECT_ONLY') != 'true' and yes('Allow creation and modification within that folder? Deletion stays disabled.')
        api = files_setup.FilesAPI(c)
        try:
            owner = prompt('Native recovery administrator username')
            password = secret('Native administrator password')
            otp = secret('Current native TOTP code') if yes('Is native TOTP enabled on this administrator?') else ''
            api.login(owner, password, otp)
            reviewed = files_setup.plan(api, c, username, source, scope, writable)
            print('Current source grants:', json.dumps(reviewed.before))
            print('Replacement grants for this account only:', json.dumps(reviewed.after))
            if yes('Replace this account’s source grants with the reviewed scope? No filesystem permissions change.'):
                self.invalidate('files')
                files_setup.apply(api, reviewed)
                self.mark('files-scopes-configured')
        finally:
            api.logout()
        print('Use a fresh target-user session to test the allowed folder and a known existing denied folder; test writes with a disposable file. Record manual evidence only after these checks.')

    def jellyfin_setup(self, action=None):
        import jellyfin_setup
        import media_setup
        c = self.c()
        h.require('media' in self.state.get('selected', []), 'Select/adopt media first')
        h.check_media(c)
        action = action or prompt('Jellyfin: bootstrap, libraries, network, viewer, new-viewer',
                        validate=lambda x: x in ('bootstrap', 'libraries', 'network', 'viewer', 'new-viewer'))
        anonymous = media_setup.LocalAPI(c, 'jellyfin', anonymous=True)
        if action == 'bootstrap':
            name = prompt('Native owner name')
            password = new_password('Native owner password (same password when resuming)')
            if yes('Initialize only an unconfigured owner or verify/resume this existing owner, without resetting credentials?'):
                self.invalidate('jellyfin')
                jellyfin_setup.bootstrap(anonymous, name, password)
                self.mark('jellyfin-owner-verified')
            return
        api = media_setup.LocalAPI(c, 'jellyfin', secret('Jellyfin administrator API key (session only)'))
        if action == 'libraries':
            reviewed = jellyfin_setup.library_plan(api)
            print('Missing native libraries:', reviewed.missing)
            print('Initial metadata downloads, realtime monitoring and expensive extraction are disabled; media stays read-only.')
            if yes('Register these exact existing roots without requesting a library scan?'):
                if reviewed.missing: self.invalidate('jellyfin')
                jellyfin_setup.library_apply(api, reviewed); self.mark('jellyfin-libraries-configured')
        elif action == 'network':
            import radarr_proxy
            h.require(c.get('TRAEFIK_PROXY_IP'), 'Use r to review and persist the single proxy address first')
            h.require(radarr_proxy.inspect_proxy(c) == c['TRAEFIK_PROXY_IP'], 'Running proxy address differs from the recorded address')
            reviewed = jellyfin_setup.network_plan(api, c)
            print('Reviewed LAN/proxy changes:', reviewed.changes)
            if yes('Apply only these network fields, preserving remote-access and other native settings?'):
                if reviewed.changes: self.invalidate('jellyfin')
                jellyfin_setup.network_apply(api, c, reviewed); self.mark('jellyfin-network-configured')
                print('Recreate Jellyfin explicitly if requested by its dashboard; test LAN and external playback classification.')
        else:
            for folder in api.request('GET', '/Library/VirtualFolders'): print(folder['ItemId'], folder['Name'], folder['Locations'])
            name = prompt('Exact native viewer name')
            libraries = [x.strip() for x in prompt('Allowed library IDs, comma separated').split(',') if x.strip()]
            remote = yes('Allow this viewer remote playback? This does not publish a server route')
            if action == 'viewer':
                reviewed = jellyfin_setup.viewer_plan(api, name, libraries, remote)
                print('Restrict viewer', reviewed.name, 'to library IDs', libraries, '| remote playback:', remote)
                if yes('Apply the reviewed non-admin policy, disabling deletion, downloads, sharing and other-user controls?'):
                    self.invalidate('jellyfin'); jellyfin_setup.viewer_apply(api, reviewed)
            else:
                password = new_password('New viewer final password (same password when resuming)')
                if yes('Create/resume this managed viewer with only the selected libraries and no deletion/admin rights?'):
                    self.invalidate('jellyfin')
                    jellyfin_setup.create_viewer(api, anonymous, c, name, password, libraries, remote)
            print('Verify native viewer login, visible/denied libraries and actual TV/tablet playback before acceptance.')

    def native_configuration(self, app=None):
        import app_configuration
        import media_setup
        c = self.c()
        app = app or prompt('Native setup: bazarr, subtitles, jellyfin or acceleration', validate=lambda x: x in ('bazarr', 'subtitles', 'jellyfin', 'acceleration'))
        if app == 'subtitles':
            h.require('media' in self.state.get('selected', []) and 'bazarr' in c.get('COMPOSE_PROFILES', '').split(','),
                      'Select media and the persistent Bazarr profile first')
            h.check_media(c)
            api = media_setup.LocalAPI(c, 'bazarr', secret('Bazarr API key (session only)'))
            kind = prompt('Assign profiles to movies or series', validate=lambda x: x in ('movies', 'series'))
            for row in api.request('GET', '/system/languages/profiles'): print(row['profileId'], row['name'])
            profile = int(prompt('Reviewed language profile ID', validate=lambda x: x.isdigit() and int(x) > 0))
            ids = [int(x) for x in prompt('Exact native IDs, comma separated', validate=lambda x: bool(re.fullmatch(r'[0-9]+(?:,[0-9]+)*', x))).split(',')]
            reviewed = app_configuration.subtitle_plan(api, kind, ids, profile)
            for row in reviewed.rows: print(row)
            print('No immediate search is requested. Existing Bazarr schedules can download subtitles for newly assigned titles.')
            if yes('Approve profile assignment only for these exact titles and the resulting scheduled subtitle eligibility?'):
                self.invalidate('bazarr')
                app_configuration.subtitle_apply(api, ids, reviewed)
                self.mark('bazarr-assignments-verified')
            return
        h.require('media' in self.state.get('selected', []), 'Select/adopt media first')
        h.require(app != 'bazarr' or 'bazarr' in h.configured_profiles(c), 'Enable the persistent bazarr profile first')
        h.check_media(c)
        if app == 'acceleration':
            import acceleration
            node = prompt('Single detected DRM render node', '/dev/dri/renderD128')
            observed, capabilities = acceleration.probe(node)
            print('Detected:', observed)
            print(capabilities)
            if yes('Save this verified device for persistent controller/systemd media deployment?'):
                c.update(JELLYFIN_ACCELERATION='yes', DRI_PATH=observed['path'], RENDER_GID=observed['gid'],
                         JELLYFIN_DRI_DEVICE=observed['device'])
                save_environment(self.environment, c)
                onboarding.record(self.state, 'jellyfin', 'configured', False); self.save()
                print('Recreate media explicitly, configure supported Jellyfin codecs, then verify a real transcode and reboot.')
            return
        api = media_setup.LocalAPI(c, app, secret('Existing ' + app + ' administrator API key (session only)'))
        if app == 'bazarr':
            arrs = {name: media_setup.LocalAPI(c, name) for name in ('radarr', 'sonarr')}
            reviewed = app_configuration.bazarr_plan(api, arrs)
            print('Configure internal Radarr/Sonarr connections; enable Hungarian/English and add a preserved-profile-safe language preset.')
            print('Existing schedules may activate when integration is enabled. The new profile is not assigned to existing media.')
            print('Changed fields:', ', '.join(reviewed.changes) or '(none)')
            if not yes('Test both routes from Bazarr, apply the reviewed settings and verify readback?'): return
            onboarding.record(self.state, app, 'configured', False); self.save()
            app_configuration.bazarr_apply(api, arrs, reviewed)
            print('Choose/test subtitle providers in Bazarr, then assign the profile to explicitly reviewed titles.')
        else:
            mbps = int(prompt('Remote limit in Mbps PER STREAM (not total bandwidth)', c.get('JELLYFIN_REMOTE_MBPS', '10'),
                              lambda x: x.isdigit() and 1 <= int(x) <= 200))
            reviewed = app_configuration.jellyfin_plan(api, mbps)
            print('Global remote per-stream limit:', reviewed.before['RemoteClientBitrateLimit'], '->', mbps * 1_000_000, 'bits/s')
            print('Users with retained native bitrate overrides:', ', '.join(x['name'] for x in reviewed.overrides) or '(none)')
            if not yes('Apply this setting while preserving all user policies and other server settings?'): return
            onboarding.record(self.state, app, 'configured', False); self.save()
            app_configuration.jellyfin_apply(api, mbps, reviewed)
            c['JELLYFIN_REMOTE_MBPS'] = str(mbps); save_environment(self.environment, c)
            print('Verified configuration. Test external playback and LAN/proxy classification; this does not prove transcoding performance.')
        self.mark(app + '-settings-applied')

    def verify_restore(self):
        import restore_verify
        c = self.c()
        target = prompt('Existing staged restore directory below ' + c['RUNTIME_ROOT'] + '/restore')
        root = restore_verify.staged(c, target)
        count = restore_verify.sqlite_check(root, c)
        if count:
            self.mark('restore-sqlite-checked')
        for database in ('authentik', 'n8n'):
            if yes('Import the staged ' + database + ' dump into a disposable, network-isolated database (1 GiB RAM budget)?'):
                restore_verify.postgres_check(c, root, database)
                self.mark('restore-' + database + '-import-checked')
        print('Database checks do not verify native login or saved-secret decryption. Complete application recovery acceptance separately.')

    def library_import(self):
        import library_import
        import media_setup
        c = self.c()
        h.require('media' in self.state.get('selected', []), 'Select/adopt media first')
        h.check_media(c)
        mode = prompt('Import mode: single or manifest', 'single', lambda x: x in ('single', 'manifest'))
        if mode == 'manifest':
            path = Path(prompt('Absolute reviewed JSON manifest path outside the checkout'))
            h.require(path.is_absolute() and path.resolve() == path and path.is_file() and path.stat().st_size <= 1048576
                      and not path.is_relative_to(h.ROOT), 'Use a canonical external manifest up to 1 MiB')
            entries = json.loads(path.read_text())
            clients = {app: media_setup.LocalAPI(c, app) for app in ('radarr', 'sonarr')}
            reviewed = library_import.batch_plan(c, clients, entries)
            for row in reviewed: print('Register' if row.create else 'Reuse', row.app, row.title, row.year, row.external_id, row.path)
            if yes('Approve every displayed folder/title mapping, unmonitored with no search/move/delete?'):
                self.invalidate('radarr', 'sonarr')
                library_import.batch_apply(c, clients, entries, reviewed)
                self.mark('library-manifest-registered')
            return
        app = prompt('Existing library: radarr or sonarr', validate=lambda x: x in ('radarr', 'sonarr'))
        api = media_setup.LocalAPI(c, app)
        for profile in api.request('GET', '/qualityprofile'): print(profile['id'], profile['name'])
        profile = int(prompt('Existing quality-profile ID', validate=lambda x: x.isdigit() and int(x) > 0))
        path = prompt('Exact existing container title directory below ' + media_setup.library_roots(c)[app])
        metadata = 'TMDB movie' if app == 'radarr' else 'TVDB series'
        external_id = int(prompt(metadata + ' ID independently matched to this folder', validate=lambda x: x.isdigit() and int(x) > 0))
        reviewed = library_import.plan(c, api, app, path, external_id, profile)
        print('Register' if reviewed.create else 'Reuse', reviewed.title, reviewed.year, '|', metadata, reviewed.external_id, '|', reviewed.path)
        print('Unmonitored, no missing/upgrade search, no rename/move/delete. Native metadata refresh and file scanning may run.')
        if yes('Have you checked title/year/edition or season mapping and approved this exact existing folder?'):
            if reviewed.create: self.invalidate(app)
            library_import.apply(c, api, reviewed)
            print('Registration verified. Inspect the native file/episode mapping; confirm existing inode/link counts and no download queue activity.')

    def media_setup(self, mode=None):
        self.require_step('applications')
        h.require('media' in self.state.get('selected', []), 'Select and start media first')
        import media_setup
        c = self.c()
        h.check_media(c)
        import media_integrations
        mode = mode or prompt('Media action: preferences, paths, connections, sync, verify-sync', 'connections',
                      lambda x: x in ('preferences', 'paths', 'connections', 'sync', 'verify-sync'))
        print('Internal native APIs only. No library import, file move, media search or torrent deletion.')
        username = prompt('Existing qBittorrent native username', 'admin')
        password = secret('Existing qBittorrent password (after manual first-password change)')
        qbit = media_setup.LocalAPI(c, 'qbittorrent')
        try:
            qbit.login(username, password)
            if mode == 'preferences':
                import qbit_settings
                print('Choose seeding limits according to your trackers. Reaching a limit stops the torrent; no torrent/data removal is configured.')
                ratio = float(prompt('Share ratio: -1 unlimited, or 1–100', '-1',
                                     lambda x: bool(re.fullmatch(r'-1|(?:[1-9][0-9]?|100)(?:\.[0-9]+)?', x))))
                minutes = int(prompt('Seeding minutes: -1 unlimited, or 60–525600', '-1',
                                     lambda x: x == '-1' or x.isdigit() and 60 <= int(x) <= 525600))
                reviewed = qbit_settings.plan(qbit, ratio, minutes)
                for key, value in reviewed.changes.items(): print(key, ':', reviewed.before[key], '->', value)
                print('Existing torrents:', len(reviewed.torrents), '| Per-torrent overrides are preserved.')
                if yes('Apply these reviewed preferences without moving files or changing individual torrent overrides?'):
                    if reviewed.changes: self.invalidate('qbittorrent')
                    qbit_settings.apply(qbit, ratio, minutes, reviewed)
                    self.mark('qbit-preferences-verified')
                return
            arrs = {app: media_setup.LocalAPI(c, app) for app in ('radarr', 'sonarr')}
            if mode == 'paths':
                changes = media_setup.plan(qbit, arrs)
                for app, endpoint, data, _ in changes: print(app, endpoint, data)
                if not changes: print('Categories and library roots already match.')
                elif yes('Apply these additive settings to the verified existing media paths?'):
                    self.invalidate('qbittorrent', 'radarr', 'sonarr')
                    media_setup.apply(qbit, arrs, changes)
                else: return
                self.mark('media-paths-verified')
                return
            prowlarr = media_setup.LocalAPI(c, 'prowlarr')
            if mode == 'verify-sync':
                print('Observed Prowlarr indexer IDs:', media_integrations.verify_sync(arrs, prowlarr.request('GET', '/indexer')))
                self.mark('media-sync-verified')
                return
            h.require(not media_setup.plan(qbit, arrs), 'Complete media paths first; use m > paths')
            review = media_integrations.plan(arrs, prowlarr, username, password)
            for line in media_integrations.summary(review): print(line)
            if mode == 'connections' and yes('Test and save these native connections (secrets retained only in native application databases)?'):
                for app in ('radarr', 'sonarr', 'prowlarr'): onboarding.record(self.state, app, 'configured', False)
                self.save()
                media_integrations.apply(arrs, prowlarr, username, password, review)
                self.mark('media-connections-tested')
                print('Native connections read back and tested. Personal indexer setup, sync verification and browser acceptance remain separate.')
            elif mode == 'sync' and yes('Trigger additive sync for these two reviewed application providers?'):
                self.invalidate('radarr', 'sonarr', 'prowlarr')
                print('Observed indexer IDs:', media_integrations.sync(prowlarr, arrs, review))
                self.mark('media-sync-verified')
        finally:
            try: qbit.logout()
            except (h.SafetyError, OSError): print('Session logout failed; invalidate the temporary session in qBittorrent.')

    def radarr_proxy(self):
        self.require_step('applications')
        import radarr_proxy
        c = self.c()
        review = radarr_proxy.inspect(c)
        print('Observed proxy IPv4:', review['address'])
        print('Radarr effective TrustedNetworks:', review['trusted'])
        print('Radarr effective OIDC client ID:', review['client_id'] or '(unset; inspect native settings)')
        print('Radarr effective OIDC authority:', review['authority'] or '(unset; inspect native settings)')
        print('Compare the actual browser authorization client_id and redirect_uri with the separate radarr-oidc provider.')
        print('Expected login: https://radarr.' + c['DOMAIN'] + '/signin-oidc')
        print('Expected logout: https://radarr.' + c['DOMAIN'] + '/signout-callback-oidc')
        print('This does not prove the cause of a redirect error. Compare the observed client ID and authority against the actual failed request.')
        if not yes('Persist this single proxy IPv4 and Radarr /32 trust for subsequent managed deployments?'): return
        c['TRAEFIK_PROXY_IP'] = review['address']
        save_environment(self.environment, c)
        onboarding.record(self.state, 'radarr', 'confirmed', False)
        self.save()
        print('Saved. Recreate infrastructure, then media using the controller in a maintenance window.')
        print('Test fresh login/logout locally, through the tunnel, and after recreation/reboot. No containers were changed now.')

    def onboarding(self):
        """Adopt existing application setup without redeployment or provider writes."""
        h.require(self.environment.is_file(), 'Configure or recover the external host.env before adoption')
        c = self.c()
        names = onboarding.selected(self.state.get('selected', []), c.get('COMPOSE_PROFILES', ''))
        print('Application evidence: selected / configured / started / native API / manually confirmed')
        print('Native API checks do not prove login, permissions or working integrations.')
        pending = onboarding.pending_bootstrap(c)
        if pending: print('Protected bootstrap/recovery work still pending (contents withheld):', ', '.join(pending))
        for name in names:
            flags = ['yes' if onboarding.ok(self.state, name, field) else '-'
                     for field in ('configured', 'started', 'verified', 'confirmed')]
            print(f"  {name:14} selected / " + ' / '.join(flags))
        print('Type adopt to inspect an existing managed stack without redeploying it.')
        name = prompt('Application to inspect/adopt (back returns)', validate=lambda x: x in names or x == 'adopt')
        if name == 'adopt':
            stack = prompt('Existing stack to adopt', validate=lambda x: x in APP_STACKS)
            h.gates(c, stack)
            h.health(c, stack)
            if not yes('Record this running stack as selected, leaving configuration and acceptance pending?'): return
            self.state['selected'] = sorted(set(self.state.get('selected', []) + [stack]))
            for app in onboarding.selected([stack], c.get('COMPOSE_PROFILES', '')):
                onboarding.record(self.state, app, 'started')
            self.mark('applications')
            return
        stack, instructions = onboarding.APPS[name]
        print(instructions)
        print('Detailed procedure:', h.ROOT / 'docs/reinstall-guide.md')
        action = prompt('Action: inspect, configured, test, confirm, revoke', 'inspect',
                        lambda x: x in ('inspect', 'configured', 'test', 'confirm', 'revoke'))
        if action == 'inspect':
            try:
                h.health(c, stack)
            except (h.SafetyError, subprocess.CalledProcessError):
                onboarding.record(self.state, name, 'started', False)
                self.save()
                raise
            onboarding.record(self.state, name, 'started')
        elif action == 'configured':
            if not yes('Have you reviewed the native configuration and recovery credentials for ' + name + '?'): return
            onboarding.record(self.state, name, 'configured')
        elif action == 'test':
            try:
                credentials = {}
                if name in ('jellyfin', 'bazarr'):
                    credentials['token'] = secret(name + ' native API key (session only)')
                elif name in ('qbittorrent', 'files', 'uptime-kuma'):
                    credentials.update(username=prompt('Native username'), password=secret('Native password (session only)'))
                    if name != 'qbittorrent' and yes('Is native TOTP enabled?'): credentials['otp'] = secret('Current TOTP code')
                onboarding.probe(c, name, **credentials)
            except (h.SafetyError, subprocess.CalledProcessError, OSError, ValueError):
                onboarding.record(self.state, name, 'verified', False)
                self.save()
                raise h.SafetyError('Native API check failed or is unsupported; review local configuration. No credentials logged.') from None
            onboarding.record(self.state, name, 'verified')
        elif action == 'confirm':
            h.require(onboarding.ok(self.state, name, 'configured') and onboarding.ok(self.state, name, 'started'),
                      'Record configuration and inspect container status first')
            if not yes('Have ALL listed manual acceptance checks passed for ' + name + '?'): return
            onboarding.record(self.state, name, 'confirmed')
        else:
            onboarding.record(self.state, name, 'confirmed', False)
            self.state['native_stacks'] = [x for x in self.state.get('native_stacks', []) if x != stack]
        self.save()
        print('Evidence saved. No application configuration or remote route was changed.')

    def save(self):
        h.atomic(self.file, json.dumps(self.state, indent=2) + '\n', 0o600)

    def workflow(self):
        """Ordered application onboarding; each write retains its own approval boundary."""
        import onboarding_flow as flow
        self.require_step('applications')
        steps = flow.steps(self.state.get('selected', []), self.c().get('COMPOSE_PROFILES', ''))
        h.require(steps, 'Select applications first')
        while True:
            progress = self.state.setdefault('flow', {})
            task_ids = [row[0] for row in steps]
            if progress.get('tasks') != task_ids:
                progress.clear(); progress.update(tasks=task_ids, cursor=0, done={})
                self.save()
            index = min(progress.get('cursor', 0), len(steps) - 1)
            step = steps[index]
            print(f'\nOnboarding {index + 1}/{len(steps)}: {step[1]}')
            print(flow.instructions(step[4], self.c()))
            print('Recorded:', progress.get('done', {}).get(step[0], 'pending'))
            action = prompt('run, next, previous, or back', 'run' if step[2] else 'next',
                            lambda x: x in ('run', 'next', 'previous'))
            if action == 'previous':
                progress['cursor'] = max(0, index - 1); self.save(); continue
            if action == 'run':
                h.require(step[2], 'This is a personal/manual acceptance step; follow the displayed instructions')
                progress.setdefault('done', {}).pop(step[0], None)
                self.save()  # A crash during an adapter must leave this task pending.
                self.last_completion = None
                getattr(self, step[2])(step[3])
                if self.last_completion:
                    progress.setdefault('done', {})[step[0]] = 'adapter completed; acceptance still separate'
                    self.save()
                continue
            if step[2]:
                h.require(step[0] in progress.get('done', {}), 'Run/reconcile this action before moving on')
            elif not yes('Have you completed the displayed steps and checked their expected result?'):
                continue
            else: progress.setdefault('done', {})[step[0]] = 'operator reviewed'
            if index == len(steps) - 1:
                progress['finished'] = True
                self.save()
                print('Onboarding walkthrough finished. Application acceptance, remote publication and reboot remain separately gated.')
                return
            progress['cursor'] = index + 1; self.save()

    def guide(self):
        """Walk through manual acceptance without restarting completed applications."""
        guide = h.ROOT / 'docs/reinstall-guide.md'
        values = self.c() if self.environment.exists() else {}
        sections = guide.read_text().split('\n## ')[1:]
        print('Manual setup and acceptance. No application is changed by this guide.')
        print('Instructions:', guide)
        for section in sections:
            title, _, body = section.partition('\n')
            key = 'guide:' + title.split(' ', 1)[0]
            if key in self.state.get('completed', []):
                if not yes('Review completed guide section: ' + title + '?'):
                    continue
            for setting in ('DOMAIN', 'LAN_IP', 'RUNTIME_ROOT', 'APPDATA_ROOT', 'SECRETS_ROOT'):
                if setting in values: body = re.sub(r'\b' + setting + r'\b', lambda match: values[setting], body)
            print('\n' + title + '\n' + body)
            if yes('Completed and verified this section (no leaves it pending)?'):
                self.mark(key)
            else:
                print('Left pending. Reopen g to continue; never mark untested setup complete.')
                return

    def tunnel_credentials(self):
        self.require_step('credentials')
        c = self.c(); root = Path(c['SECRETS_ROOT']); path = root / 'tunnel-credentials'
        print('\nOnly locally managed tunnels are accepted. A dashboard connector token cannot control local ingress.')
        token = secret('Cloudflare account Tunnel Edit token (session only; not saved)')
        api = cloudflare(token)
        if path.exists():
            credentials = verify_local_tunnel(api, json.loads(path.read_text()))
        else:
            mode = prompt('Create a local tunnel via API, or import local credentials JSON', 'create', lambda x: x in ('create', 'import'))
            if mode == 'create':
                account = self.state['cloudflare']['account_id']
                name = prompt('Unique tunnel name', 'homelab')
                h.require(yes(f'Create a LOCAL tunnel named {name} in account {account}?'), 'Tunnel creation cancelled')
                pending = self.directory / 'tunnel-pending.json'
                h.require(not pending.exists(), 'An earlier creation attempt is pending. Inspect protected tunnel-pending.json/account state; do not create another tunnel blindly.')
                credentials = create_local_tunnel(api, account, name,
                    lambda data: h.atomic(pending, json.dumps(data) + '\n', 0o600))
            else:
                source = Path(prompt('Absolute path to locally managed tunnel credentials JSON'))
                h.require(source.is_absolute() and source.is_file(), 'Choose an existing JSON file')
                credentials = verify_local_tunnel(api, json.loads(source.read_text()))
            h.atomic(path, json.dumps(credentials) + '\n', 0o600)
            os.chown(path, 65532, 65532)
        os.chown(path, 65532, 65532)
        path.chmod(0o600)
        c['TUNNEL_ID'] = credentials['TunnelID']; save_environment(self.environment, c)
        self.mark('tunnel-credentials')
        print('Local tunnel credentials stored. No ingress configuration was uploaded to Cloudflare.')

    def remote(self):
        self.require_step('identity', 'tunnel-credentials')
        c = self.c()
        print('Remote candidates:', ', '.join(REMOTE))
        print('Never exported: Jellyfin streaming, Dockge, terminal, Traefik dashboard, AdGuard, Beszel, SSH, databases.')
        names = selected_apps(prompt('Exact app names to publish (none disables all)', c['REMOTE_APPS'] or ','.join(self.state.get('desired_remote_apps', []))))
        deployed = set(self.state.get('selected', [])) | {'identity', 'infrastructure'}
        h.require(all(REMOTE[name] in deployed for name in names), 'Start and configure each selected app stack first')
        h.require('bazarr' not in names or 'bazarr' in h.configured_profiles(c), 'Enable Bazarr before publication')
        native_names = {'home': 'homepage', 'torrent': 'qbittorrent', 'ai': 'open-webui',
                        'status': 'uptime-kuma', 'hooks': 'n8n', 'yuvomi': 'yuvomi'}
        h.require(all(name == 'auth' or onboarding.ok(self.state, native_names.get(name, name), 'confirmed')
                      for name in names), 'Confirm local acceptance for each published application using menu a first')
        if 'yuvomi' in names:
            print('Use yuvomi.DOMAIN everywhere. Confirm native permissions and local recovery login before publishing.')
        if 'hooks' in names:
            h.require(yes('Does every published production webhook enforce a secret header/signature, without interactive Cloudflare Access challenges?'),
                      'Authenticated workflow setup is required before publishing hooks')
        print('Local routes:', ', '.join(name + '.' + c['DOMAIN'] for name in names) or '(none)')
        print('DNS CNAMEs must exist on Cloudflare; the installer creates exact records by API. Ingress/origin rules remain only in local runtime files.')
        if not yes('Apply this reviewed remote allowlist and start/stop the tunnel accordingly?'): return
        for name in names: tls_origin(c, name + '.' + c['DOMAIN'])
        if names:
            data = validate_tunnel_credentials(json.loads((Path(c['SECRETS_ROOT']) / 'tunnel-credentials').read_text()))
            h.require(data['TunnelID'] == c['TUNNEL_ID'], 'Configured tunnel ID differs from its credentials')
            token = (Path(c['SECRETS_ROOT']) / 'cloudflare-dns-token').read_text().strip()
            ensure_dns(cloudflare(token), self.state['cloudflare']['zone_id'], c['TUNNEL_ID'],
                       [name + '.' + c['DOMAIN'] for name in names])
        # Close the old transport before changing routes. A failure leaves it stopped, never broadly exposed.
        h.compose(c, 'infrastructure', '--profile', 'tunnel', 'stop', 'cloudflared')
        c.update(REMOTE_APPS=','.join(names), REMOTE_READY='yes' if names else 'no')
        save_environment(self.environment, c); self.controller('render')
        if names:
            h.compose(c, 'infrastructure', '--profile', 'tunnel', 'run', '--rm', '--no-deps', 'cloudflared',
                      'tunnel', '--config', '/etc/cloudflared/config.yml', 'ingress', 'validate')
            h.compose(c, 'infrastructure', '--profile', 'tunnel', 'up', '-d', '--no-deps', '--force-recreate', 'cloudflared')
        self.state['desired_remote_apps'] = names
        self.mark('remote')
        print('Remote allowlist applied locally. Removed hostnames may retain DNS but have no matching local route (404).')

    def disable_remote(self):
        c = self.c()
        if not yes('Immediately remove all local tunnel routes and stop cloudflared?'): return
        c.update(REMOTE_APPS='', REMOTE_READY='no')
        save_environment(self.environment, c)
        self.controller('render')
        # Closing the local routers first also works if Docker control subsequently fails.
        h.compose(c, 'infrastructure', '--profile', 'tunnel', 'stop', 'cloudflared')
        self.mark('remote-disabled')
        print('Tunnel disabled locally. No Cloudflare DNS records were deleted.')

    def operations(self):
        self.require_step('applications')
        self.controller('backup-init') if yes('Initialize the configured Restic repository now (only if not initialized)?') else None
        if yes('Run an application-consistent backup and integrity sample now?'):
            self.controller('backup'); self.controller('backup-check'); self.mark('backup')
        if yes('Install systemd units and Docker LAN-startup guard (no services are enabled or restarted)?'):
            h.run([sys.executable, h.ROOT / 'scripts/lib/install_systemd.py'])
            self.mark('units')
        if yes('Review and apply the Docker-compatible firewall? Keep console and a second SSH session open.'):
            h.run([sys.executable, h.ROOT / 'scripts/lib/firewall.py', '--dry-run'])
            if yes('Does ADMIN_CIDRS include this SSH client, and is console recovery available?'):
                h.run([sys.executable, h.ROOT / 'scripts/lib/firewall.py', '--apply'])
                self.mark('firewall')
        if 'units' in self.state['completed'] and yes('Enable mount-guard and host-monitor timers?'):
            h.run(['systemctl', 'enable', '--now', 'homelab-mount-guard.timer', 'homelab-monitor.timer'])
        if 'units' in self.state['completed'] and 'media' in self.state.get('selected', []) and yes('Enable verified-mount media startup on boot?'):
            h.run(['systemctl', 'enable', '--now', 'homelab-media.service'])
        if 'units' in self.state['completed']:
            for stack in ('storage', 'management', 'family', 'ai'):
                if stack in self.state.get('selected', []) and yes(f'Enable verified-mount {stack} startup on boot?'):
                    h.run(['systemctl', 'enable', '--now', f'homelab-{stack}.service'])
        if 'units' in self.state['completed'] and 'firewall' in self.state['completed'] and yes('Persist the already-tested firewall at boot?'):
            h.run(['systemctl', 'enable', 'homelab-firewall.service'])
        if 'units' in self.state['completed'] and 'backup' in self.state['completed']:
            print('A staged restore drill is still required; no live application/media restore is automated.')
            if yes('Have you verified a staged restore/db import and stored the recovery key offline? Enable backup timers?'):
                h.run(['systemctl', 'enable', '--now', 'homelab-backup.timer', 'homelab-backup-check.timer'])
                self.mark('backup-scheduled')
        self.mark('operations')

    def update(self):
        record = self.directory / 'release.json'
        h.require(record.exists(), 'Use install.sh --repo OWNER/REPOSITORY for a release-managed installation; this development checkout has no managed release.')
        state = json.loads(record.read_text())
        import releases as launcher
        try:
            if state.get('private'):
                os.environ['GITHUB_TOKEN'] = secret('GitHub read-only source token (session only)')
            latest = launcher.latest_release(state['repository'])
            print('Installed:', state['release'], '| latest stable:', latest)
            if latest == state['release']:
                print('Already on the latest published release. No source changed.'); return
            print('Modified release files block updates. A successful current-release backup is required after setup.')
            if yes('Review and install the new release source now? Applications redeploy only in a separate explicit step.'):
                command = [sys.executable, str(h.ROOT / 'scripts/lib/releases.py'), '--repo', state['repository'],
                           '--target', str(h.ROOT), '--state-dir', str(self.directory), '--update']
                if state.get('private'): command.append('--private')
                os.execv(sys.executable, command)
        except launcher.InstallError as exc:
            raise h.SafetyError(str(exc)) from None
        finally:
            os.environ.pop('GITHUB_TOKEN', None)

    def first_install(self):
        print('New household installation: choose the storage layout, then create or reuse media directories.')
        print('Before continuing: Debian 13, working sudo/key-based SSH, ext4 storage. One Debian disk is sufficient. '
              'Disconnect any drives containing retained media during Debian installation.')
        hints = {
            'storage': 'Choose new for an empty library, or existing to reuse movie and TV directories. '
                       'Review the disk UUID and any missing download directories before approving.',
            'credentials': 'Have the Cloudflare zone-scoped DNS token and your password manager ready.',
            'identity': 'Keep a local SSH session open while testing MFA and router DNS. '
                        'Use back and u for account provisioning, then n to resume.',
            'applications': 'Prepare the dedicated ttyd key and known_hosts (PDF page 8). '
                            'Choose household to start the complete installation.',
            'operations': 'Before applying the firewall, enroll the Tailscale devices and use t from the menu. '
                          'Follow PDF pages 12-14 for private access, direct Jellyfin and the first backup.',
        }
        for number, (key, label, method) in enumerate(STAGES, 1):
            if key == 'update':
                break
            if key == 'tunnel-credentials' and not self.state.get('flow', {}).get('finished'):
                print('Local applications are running. Complete their first logins and test one film from the HDD.')
                if not yes('Continue with the guided application onboarding now?', True):
                    return
                self.workflow()
            if key in self.state['completed']:
                continue
            print(f'Step {number}: {label}')
            if key in hints:
                print(hints[key])
            if not yes('Open this step now? Choose no to pause and n to resume.', True):
                return
            getattr(self, method)()
            if key not in self.state['completed']:
                print('Step pending. Select n to resume after reviewing the prerequisites.')
                return
        print('Installation stages recorded. Check external access, playback and restart using the PDF checklist.')

    def menu(self):
        actions = [(key, label, getattr(self, method)) for key, label, method in STAGES]
        print('HomeLab console installer. Host-only files:', self.directory)
        print('The OS/internal disk formatting must already be complete. Existing external media is never erased or repermissioned.')
        print('Production installs use verified release archives; local settings are outside source. Type back in a form to return.')
        while True:
            installer_ui.menu(actions, self.state.get('completed', []))
            try:
                choice = prompt('Choose a step', '0' if self.state['completed'] else 'n')
                if choice == '?':
                    installer_ui.tools()
                    choice = prompt('Tool key, or back')
                if choice == '0': return
                if choice == 'n': self.first_install(); continue
                if choice == 'w': self.workflow(); continue
                if choice == 'g': self.guide(); continue
                if choice == 'a': self.onboarding(); continue
                if choice == 'r': self.radarr_proxy(); continue
                if choice == 'm': self.media_setup(); continue
                if choice == 'v': self.verify_restore(); continue
                if choice == 'c': self.native_configuration(); continue
                if choice == 'o': self.native_identity(); continue
                if choice == 'u': self.identity_users(); continue
                if choice == 'e': self.email_setup(); continue
                if choice == 'i': self.ai_setup(); continue
                if choice == 'b': self.host_agent(); continue
                if choice == 'k': self.monitoring_setup(); continue
                if choice == 't': self.tailscale_setup(); continue
                if choice == 'l': self.library_import(); continue
                if choice == 'j': self.jellyfin_setup(); continue
                if choice == 'f': self.files_setup(); continue
                if choice == 'p': h.preflight(); continue
                if choice == 'd': self.disable_remote(); continue
                h.require(choice.isdigit() and 1 <= int(choice) <= len(actions), 'Choose a listed step')
                actions[int(choice) - 1][2]()
            except Back:
                print('Returned to menu. Earlier completed actions are retained.')
            except KeyboardInterrupt:
                print('\nInterrupted step. Review its output; recorded preparation can be resumed.')
            except (h.SafetyError, APIError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
                print('Step stopped:', str(exc))
                print('Resolve the issue and retry; no destructive reset is offered.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', default='/etc/homelab')
    parser.add_argument('--preview', action='store_true', help='Display the real menu without host access or changes')
    args = parser.parse_args()
    if args.preview:
        installer_ui.menu(STAGES, [])
        return
    h.require(sys.stdin.isatty(), 'An interactive terminal is required')
    h.root_only()
    os_info = Path('/etc/os-release').read_text()
    h.require(re.search(r'^ID=debian$', os_info, re.MULTILINE) and re.search(r'^VERSION_CODENAME=trixie$', os_info, re.MULTILINE),
              'The interactive installer targets Debian 13 trixie.')
    directory = Path(args.state_dir)
    h.require(directory.is_absolute() and directory.resolve() == directory and not any(x in str(directory) for x in (' ', '\n', '\r')),
              'Use a dedicated canonical configuration directory without spaces')
    h.require(directory != h.ROOT and h.ROOT not in directory.parents and directory not in h.ROOT.parents,
              'Host configuration must be outside the Git checkout')
    defaults = h.read_env(h.ROOT / '.env.example')
    defaults['HOMELAB_CONFIG_DIR'] = str(directory)
    h.validate_paths(defaults)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    h.require(directory.stat().st_uid == os.geteuid(), 'Installer configuration directory must be root-owned')
    h.require(directory.stat().st_mode & 0o077 == 0, 'Installer configuration directory must be mode 0700')
    import fcntl
    with open(directory / 'wizard.lock', 'a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise h.SafetyError('Another interactive installer is running')
        Wizard(directory).menu()


if __name__ == '__main__':
    try: main()
    except (h.SafetyError, APIError, OSError, ValueError) as exc: sys.exit('ERROR: ' + str(exc))
    except (KeyboardInterrupt, EOFError): sys.exit('\nInstaller closed; completed state retained.')
