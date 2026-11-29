#!/usr/bin/env python3
"""Native FileBrowser bootstrap and scopes on disposable, networkless storage."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/lib'))
import homelab as h
import files_setup as f


def main():
    name = 'homelab-files-onboard-' + secrets.token_hex(6)
    docker = ['docker', '--context', 'desktop-linux']
    env = {**os.environ, **h.config(example=True)}
    source = json.loads(subprocess.check_output(docker + ['compose', '--env-file', str(ROOT / '.env.example'),
        '-f', str(ROOT / 'stacks/storage/compose.yaml'), 'config', '--format', 'json'], env=env, text=True))
    service = source['services']['files']
    for key in ('volumes', 'ports', 'networks', 'depends_on', 'profiles', 'labels'): service.pop(key, None)
    service.update(user='1000:1000', network_mode='none', volumes=['state:/home/filebrowser/data', 'data:/srv'])
    helper = {'image': 'python:3.13.11-alpine3.23', 'network_mode': 'none', 'read_only': True,
              'cap_drop': ['ALL'], 'cap_add': ['CHOWN'], 'security_opt': ['no-new-privileges:true'],
              'volumes': service['volumes'], 'entrypoint': ['python', '-']}
    owner = secrets.token_urlsafe(24); viewer = secrets.token_urlsafe(24)
    settings = {'http': {'port': 8080}, 'server': {'cacheDir': '/home/filebrowser/data/tmp', 'sources': [
        {'path': '/srv/personal', 'name': 'Personal', 'config': {'defaultEnabled': False}},
        {'path': '/srv/shared', 'name': 'Shared', 'config': {'defaultEnabled': False}},
        {'path': '/srv/media', 'name': 'Media', 'config': {'defaultEnabled': False}},
        {'path': '/srv/downloads', 'name': 'Downloads', 'config': {'defaultEnabled': False}}]},
        'auth': {'methods': {'password': {'enabled': True, 'signup': False, 'adminUsername': 'owner', 'adminPassword': owner}}}}
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        base = Path(temporary).resolve(); (base / 'shared/team').mkdir(parents=True); (base / 'shared/private').mkdir()
        c = {'DATA_ROOT': str(base)}
        path = base / 'compose.json'
        path.write_text(json.dumps({'name': name, 'services': {'files': service, 'initialize': helper}, 'volumes': {'state': {}, 'data': {}}}))
        command = docker + ['compose', '-f', str(path)]
        def compose(*args, input=None, timeout=180):
            return subprocess.run(command + list(args), input=input, text=True, check=True, capture_output=True, timeout=timeout)
        def transport(config, stack, *args, **kwargs):
            assert stack == 'storage' and args[:3] == ('exec', '-T', 'files')
            return compose(*args, input=kwargs.get('stdin_text'), timeout=30).stdout
        def start():
            compose('up', '-d', '--force-recreate', 'files')
            ident = compose('ps', '--all', '-q', 'files').stdout.strip()
            state = json.loads(subprocess.check_output(docker + ['inspect', ident], text=True))[0]
            assert state['HostConfig']['NetworkMode'] == 'none' and not state['HostConfig']['PortBindings']
            assert all(x['Type'] != 'bind' for x in state['Mounts'])
            for _ in range(90):
                current = json.loads(subprocess.check_output(docker + ['inspect', ident], text=True))[0]
                assert current['State']['Running'], 'Native FileBrowser stopped before login readiness'
                try:
                    api = f.FilesAPI(c); api.login('owner', owner); return api
                except h.SafetyError: time.sleep(1)
            raise AssertionError('Native owner login timed out')
        try:
            initialization = 'import os,json\nfrom pathlib import Path\n'
            initialization += "paths=['/home/filebrowser/data','/srv/personal','/srv/shared','/srv/shared/team','/srv/shared/private','/srv/media','/srv/downloads']\n"
            initialization += 'for p in paths: Path(p).mkdir(parents=True,exist_ok=True)\n'
            initialization += 'p=Path("/home/filebrowser/data/config.yaml")\np.write_text(' + repr(json.dumps(settings)) + ')\np.chmod(0o600)\nos.chown(p,1000,1000)\n'
            initialization += 'for p in paths: os.chown(p,1000,1000)\n'
            compose('run', '--rm', '-T', 'initialize', input=initialization)
            with patch.object(h, 'compose', side_effect=transport):
                api = start()
                api.request('POST', '/users', {'data': {'username': 'reader', 'password': viewer,
                    'permissions': {'admin': False}, 'scopes': []}})
                reviewed = f.plan(api, c, 'reader', 'Shared', '/team')
                original = api.request
                def lost(method, endpoint, *args, **kwargs):
                    result = original(method, endpoint, *args, **kwargs)
                    if method == 'PATCH': raise ConnectionError('Injected after native scope write')
                    return result
                api.request = lost
                try: f.apply(api, reviewed)
                except ConnectionError: pass
                else: raise AssertionError('Write interruption did not occur')
                api = start()
                reviewed = f.plan(api, c, 'reader', 'Shared', '/team'); assert reviewed.before == reviewed.after
                f.apply(api, reviewed)
                assert isinstance(api.request('GET', '/resources', query={'source': 'Shared', 'path': '/private'}), dict)
                user = f.FilesAPI(c); user.login('reader', viewer)
                # Resource paths are relative to the user's scoped root, not the source root.
                f.probe(user, 'Shared', '/', '/../private')
                for source in ('Personal', 'Media', 'Downloads'):
                    assert isinstance(api.request('GET', '/resources', query={'source': source, 'path': '/'}), dict)
                    try: user.request('GET', '/resources', query={'source': source, 'path': '/'})
                    except f.NativeHTTPError as error: assert error.status in (403, 404)
                    else: raise AssertionError('Normal user unexpectedly sees ' + source)
                user.logout(); api.logout()
            print('PASS: isolated native FileBrowser owner, scoped user, lost-write recovery, recreation and allowed/denied directory access.')
        except Exception as error:
            diagnostic = Path(tempfile.gettempdir()) / (name + '.log')
            logs = compose('logs', '--no-color', 'files').stdout
            h.atomic(diagnostic, (getattr(error, 'stderr', '') or '') + logs, 0o600)
            print('Private diagnostic: ' + str(diagnostic))
            raise
        finally: compose('down', '--volumes', '--remove-orphans')


if __name__ == '__main__': main()
