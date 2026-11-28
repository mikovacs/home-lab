"""Pinned FileBrowser Quantum native scoped access, without filesystem mutations."""
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
import re
from urllib.parse import quote

import homelab as h
from media_setup import LocalAPI, NativeHTTPError

SOURCES = {'Personal': 'files', 'Shared': 'shared'}


class FilesAPI(LocalAPI):
    def __init__(self, c):
        self.c, self.app, self.stack = c, 'files', 'storage'
        self.base, self.prefix, self.headers = 'http://127.0.0.1:8080', '/api', {}

    def login(self, username, password, otp=''):
        self.headers = {'X-Password': quote(password, safe='')}
        if otp: self.headers['X-Secret'] = otp
        try:
            _, body = self.request('POST', '/auth/login', query={'username': username}, raw=True)
            token = body.strip().strip('"')
            h.require(re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', token), 'Invalid native session token')
            self.headers['Authorization'] = 'Bearer ' + token
        except Exception:
            self.headers.clear()
            raise
        finally:
            self.headers.pop('X-Secret', None)

    def logout(self):
        try:
            if 'Authorization' in self.headers: self.request('POST', '/auth/logout', raw=True)
        finally: self.headers.clear()


def scope_path(c, source, scope):
    h.require(source in SOURCES and isinstance(scope, str) and scope.startswith('/') and not scope.startswith('//') and
              str(PurePosixPath(scope)) == scope and '..' not in PurePosixPath(scope).parts and
              not any(ord(x) < 32 for x in scope), 'Use a canonical absolute path within Personal or Shared')
    root = Path(c['DATA_ROOT']) / SOURCES[source]
    candidate = root / scope.lstrip('/')
    h.require(root.is_dir() and root.resolve() == root and candidate.is_dir() and candidate.resolve() == candidate,
              'Scope must be an existing directory without symlink traversal; no directory is created')
    h.require(candidate.stat().st_dev == root.stat().st_dev, 'Scope crosses a filesystem boundary')
    return scope


@dataclass
class ScopePlan:
    username: str
    before: list = field(repr=False)
    after: list


def plan(api, c, username, source, scope, writable=False):
    scope_path(c, source, scope)
    actor = api.request('GET', '/users', query={'username': 'self'})
    h.require(actor.get('permissions', {}).get('admin') is True, 'Native administrator session required')
    user = api.request('GET', '/users', query={'username': username})
    h.require(user.get('username') == username and user.get('permissions', {}).get('admin') is False,
              'Choose an existing non-administrator user; administrator access cannot be scoped')
    existing = user.get('scopes')
    h.require(isinstance(existing, list), 'Unsupported native scopes response')
    matches = [x for x in existing if x.get('name') == source]
    h.require(len(matches) <= 1, 'Duplicate source scopes require manual review')
    desired = deepcopy(matches[0]) if matches else {'name': source}
    desired.update(scope=scope, permissions={'configured': True, 'view': True, 'download': True,
                                          'create': writable, 'modify': writable, 'delete': False})
    # This is an explicit replacement of all source grants for this one account.
    # Preserve this source's quota, never global roles, password, MFA or other users.
    return ScopePlan(username, deepcopy(existing), [desired])


def apply(api, reviewed):
    user = api.request('GET', '/users', query={'username': reviewed.username})
    h.require(user.get('permissions', {}).get('admin') is False and user.get('scopes') == reviewed.before,
              'Account grants changed after review')
    if reviewed.before != reviewed.after:
        api.request('PATCH', '/users', {'which': ['scopes'], 'data': {'username': reviewed.username, 'scopes': reviewed.after}},
                    query={'username': reviewed.username})
    current = api.request('GET', '/users', query={'username': reviewed.username})
    h.require(current.get('scopes') == reviewed.after, 'Source scope readback differs; review native settings')


def probe(api, source, allowed, denied):
    """Use the target user's session; existing denied path must be established separately."""
    h.require(source in SOURCES and allowed != denied, 'Choose distinct allowed and denied paths')
    def read(path):
        return api.request('GET', '/resources', query={'source': source, 'path': path,
                           'content': 'false', 'metadata': 'false', 'skipExtendedAttrs': 'true'})
    h.require(isinstance(read(allowed), dict), 'Allowed directory did not return native resource information')
    try: read(denied)
    except NativeHTTPError as error:
        h.require(error.status in (403, 404), 'Denied path failed for an unrelated reason')
    else: raise h.SafetyError('The target user can access the intended denied path')


def bootstrap_path(c):
    root = Path(c['SECRETS_ROOT'])
    h.require(root.is_dir() and root.resolve() == root and root.stat().st_mode & 0o077 == 0,
              'FileBrowser bootstrap requires the canonical private secrets directory')
    path = root / 'files-bootstrap.json'
    h.require(not path.is_symlink() and not path.with_suffix('.verified').is_symlink(), 'Bootstrap file cannot be symlinked')
    return path


def bootstrap_credentials(c):
    import json
    path = bootstrap_path(c)
    verified = path.with_suffix('.verified')
    h.require(not (path.exists() and verified.exists()), 'Conflicting bootstrap cleanup state')
    if verified.exists(): path = verified
    if not path.exists(): return None
    h.require(path.stat().st_mode & 0o077 == 0, 'Bootstrap file must be private')
    value = json.loads(path.read_text())
    h.require(value.get('managed') == 'homelab-files-bootstrap-v1' and
              isinstance(value.get('username'), str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', value['username']) and
              isinstance(value.get('password'), str) and len(value['password']) >= 14,
              'Invalid protected FileBrowser bootstrap credentials')
    return value


def prepare_bootstrap(c, username, password):
    import json
    from jellyfin_setup import password_check
    password_check(password)
    h.require(re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', username), 'Choose a simple native recovery administrator name')
    path = bootstrap_path(c)
    desired = {'managed': 'homelab-files-bootstrap-v1', 'username': username, 'password': password}
    existing = bootstrap_credentials(c)
    if existing:
        h.require(existing == desired, 'Existing bootstrap credentials differ; retain them for resume')
        return
    appdata = Path(c['APPDATA_ROOT']) / 'files'
    h.require(appdata.is_dir() and appdata.resolve() == appdata and not any(appdata.iterdir()),
              'FileBrowser already has application data; do not bootstrap or reset an existing installation')
    h.atomic(path, json.dumps(desired) + '\n', 0o600)


def verify_bootstrap(c, api):
    """Verify native owner before removing temporary configuration credentials."""
    value = bootstrap_credentials(c)
    h.require(value is not None, 'No pending FileBrowser bootstrap')
    database = Path(c['APPDATA_ROOT']) / 'files/database.sqlite'
    h.require(database.is_file() and database.resolve() == database, 'Native database is missing or redirected')
    try:
        api.login(value['username'], value['password'])
        user = api.request('GET', '/users', query={'username': 'self'})
        h.require(user.get('username') == value['username'] and user.get('permissions', {}).get('admin') is True,
                  'Bootstrap login did not verify the native recovery administrator')
    finally: api.logout()


def require_initial_owner(c):
    """Direct controller/boot starts must not fall back to logging a random password."""
    import json
    database = Path(c['APPDATA_ROOT']) / 'files/database.sqlite'
    h.require(not database.is_symlink() and database.parent.resolve() == database.parent,
              'FileBrowser database path cannot be redirected')
    if database.is_file(): return
    initial = bootstrap_credentials(c)
    h.require(initial is not None and bootstrap_path(c).is_file(),
              'Fresh FileBrowser requires protected first-owner credentials; use installer application selection first')
    config = Path(c['RUNTIME_ROOT']) / 'files.yaml'
    h.require(config.is_file() and not config.is_symlink() and config.stat().st_mode & 0o077 == 0,
              'Render a private FileBrowser configuration before first startup')
    password = json.loads(config.read_text()).get('auth', {}).get('methods', {}).get('password', {})
    h.require(password.get('adminUsername') == initial['username'] and password.get('adminPassword') == initial['password'],
              'Rendered FileBrowser bootstrap differs; render the reviewed credentials before startup')
