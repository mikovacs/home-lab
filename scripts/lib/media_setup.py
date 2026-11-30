"""Small, additive media API plans. Never import, search, move or delete media."""
from http.cookies import SimpleCookie
import json
from pathlib import Path
import re
import secrets
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET

import homelab as h

PORTS = {'qbittorrent': 8080, 'radarr': 7878, 'sonarr': 8989, 'prowlarr': 9696, 'bazarr': 6767, 'jellyfin': 8096}
def library_roots(c):
    layout = h.media_layout(c)
    return {'radarr': '/data/' + layout['MOVIES_DIR'], 'sonarr': '/data/' + layout['TV_DIR']}


def categories(c):
    complete = '/data/' + h.media_layout(c)['COMPLETE_DIR']
    return {name: complete + '/' + name for name in ('movies', 'tv')}


ROOTS = library_roots({})
CATEGORIES = categories({})


class NativeHTTPError(h.SafetyError):
    def __init__(self, status):
        self.status = status
        super().__init__('Native API returned HTTP ' + str(status) + '; response body withheld')


class LocalAPI:
    def __init__(self, c, app, token=None, *, anonymous=False):
        h.require(app in PORTS, 'Unsupported native media API')
        self.c, self.app = c, app
        self.headers = {}
        self.base = f'http://127.0.0.1:{PORTS[app]}'
        self.prefix = '/api/v2' if app == 'qbittorrent' else '/api/v1' if app == 'prowlarr' else '/api/v3'
        if app in ('bazarr', 'jellyfin'):
            h.require(anonymous and app == 'jellyfin' or isinstance(token, str) and 16 <= len(token) <= 512 and re.fullmatch(r'[A-Za-z0-9._~-]+', token),
                      'Enter a valid native API token through hidden input')
            self.prefix = '/api' if app == 'bazarr' else ''
            if app == 'bazarr': self.headers['X-API-KEY'] = token
            elif anonymous:
                self.headers['Authorization'] = ('MediaBrowser Client="HomeLab installer", Device="Console", '
                    'DeviceId="homelab-installer-' + secrets.token_hex(16) + '", Version="1"')
            else: self.headers['Authorization'] = 'MediaBrowser Token="' + token + '"'
        elif app != 'qbittorrent':
            path = Path(c['APPDATA_ROOT']) / app / 'config.xml'
            h.require(path.is_file() and not path.is_symlink(), 'Missing or symlinked native configuration')
            root = ET.fromstring(path.read_text())
            h.require(not root.findtext('UrlBase', '').strip('/'), 'Nonempty native URL base requires separate integration review')
            key = root.findtext('ApiKey', '')
            h.require(len(key) == 32 and all(x in '0123456789abcdefABCDEF' for x in key), 'Invalid native API key')
            self.headers['X-Api-Key'] = key

    def request(self, method, path, data=None, form=False, raw=False, query=None):
        h.require(method in ('GET', 'POST', 'PUT', 'PATCH') and path.startswith('/') and '?' not in path and '\n' not in path,
                  'Unsupported media request')
        headers = {**self.headers, 'Origin': self.base, 'Referer': self.base + '/'}
        h.require(query is None or isinstance(query, dict) and all(isinstance(k, str) for k in query), 'Invalid query parameters')
        suffix = '?' + urllib.parse.urlencode(query) if query else ''
        options = []
        if data is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
            body = urllib.parse.urlencode(data, doseq=True) if form else json.dumps(data)
            options.append('data = ' + json.dumps(body, ensure_ascii=False))
        options += ['header = ' + json.dumps(k + ': ' + v) for k, v in headers.items()]
        try:
            result = h.compose(self.c, getattr(self, 'stack', 'media'), 'exec', '-T', self.app, 'curl', '--disable', '--silent',
                               '--include', '--max-time', '20', '--max-filesize', '1048576',
                               '--request', method, '--config', '-', self.base + self.prefix + path + suffix,
                               capture=True, stdin_text='\n'.join(options) + '\n')
        except subprocess.CalledProcessError:
            raise h.SafetyError('Native media API request failed; inspect local readiness and credentials') from None
        head, separator, body = result.replace('\r\n', '\n').partition('\n\n')
        status = head.splitlines()[0].split() if head else []
        h.require(separator and len(status) >= 2 and status[1].isdigit(), 'Invalid native HTTP response')
        if status[1] not in ('200', '201', '202', '204'): raise NativeHTTPError(int(status[1]))
        if raw: return head, body
        try: return json.loads(body) if body.strip() else None
        except ValueError: raise h.SafetyError('Native media API did not return JSON') from None

    def login(self, username, password):
        h.require(self.app == 'qbittorrent', 'Only qBittorrent uses cookie login')
        head, body = self.request('POST', '/auth/login', {'username': username, 'password': password}, form=True, raw=True)
        cookies = SimpleCookie()
        for line in head.splitlines():
            if line.lower().startswith('set-cookie:'): cookies.load(line.split(':', 1)[1].strip())
        # 5.3 uses an empty response and a port-qualified QBT_SID cookie.
        # Older versions use Ok. and SID. HTTP 200 alone never proves login.
        names = [name for name in ('SID', 'QBT_SID_' + str(urllib.parse.urlsplit(self.base).port)) if name in cookies]
        h.require(body.strip() in ('', 'Ok.') and len(names) == 1, 'qBittorrent native login failed; change the initial password manually first')
        sid = cookies[names[0]].value
        h.require(re.fullmatch(r'[A-Za-z0-9_+/-]{1,256}={0,2}', sid), 'Unexpected session cookie')
        self.headers['Cookie'] = names[0] + '=' + sid

    def logout(self):
        if 'Cookie' in self.headers:
            try:
                self.request('POST', '/auth/logout', raw=True)
            except NativeHTTPError as error:
                # Native client connection tests may invalidate a previously issued
                # session. There is then nothing left to revoke for this cookie.
                if error.status not in (401, 403): raise
            finally: self.headers.pop('Cookie', None)


def plan(qbit, arrs):
    """Read every target before proposing any write; existing conflicting settings stay intact."""
    changes = []
    existing_categories = qbit.request('GET', '/torrents/categories')
    h.require(isinstance(existing_categories, dict), 'Invalid qBittorrent categories response')
    for name, path in categories(getattr(qbit, 'c', {})).items():
        existing = existing_categories.get(name)
        h.require(existing is None or existing.get('savePath') == path,
                  f'Conflicting qBittorrent {name} category; review manually without moving files')
        if existing is None:
            changes.append(('qbittorrent', '/torrents/createCategory', {'category': name, 'savePath': path}, True))
    for app, api in arrs.items():
        roots = api.request('GET', '/rootfolder')
        h.require(isinstance(roots, list), 'Invalid root folder response')
        path = library_roots(getattr(qbit, 'c', {}))[app]
        matches = [x for x in roots if x.get('path', '').rstrip('/') == path]
        h.require(len(matches) <= 1, 'Duplicate media roots require manual review')
        if not matches:
            changes.append((app, '/rootfolder', {'path': path}, False))
    return changes


def apply(qbit, arrs, approved):
    # Re-read immediately before mutations. New conflicts or changed plans stop the operation.
    current = plan(qbit, arrs)
    h.require(current == approved, 'Media settings changed after review; build a fresh plan')
    clients = {'qbittorrent': qbit, **arrs}
    for app, path, data, form in current:
        clients[app].request('POST', path, data, form=form, raw=form)
    h.require(not plan(qbit, arrs), 'Media settings did not persist; inspect before retrying')
