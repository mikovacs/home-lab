#!/usr/bin/env python3
"""Native media integration on an internal-only network and disposable volumes."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/lib'))
import homelab as h
from media_setup import LocalAPI
import media_setup as paths
import media_integrations as connections


def main():
    name = 'homelab-media-connect-' + secrets.token_hex(6)
    docker = ['docker', '--context', 'desktop-linux']
    env = {**os.environ, **h.config(example=True)}
    source = json.loads(subprocess.check_output(docker + ['compose', '--env-file', str(ROOT / '.env.example'),
        '-f', str(ROOT / 'stacks/media/compose.yaml'), 'config', '--format', 'json'], env=env, text=True))
    names = ('qbittorrent', 'radarr', 'sonarr', 'prowlarr')
    services = {}; volumes = {'data': {}}
    for app in names:
        service = source['services'][app]
        for key in ('volumes', 'ports', 'networks', 'depends_on', 'profiles', 'labels'): service.pop(key, None)
        service.update(volumes=[app + ':/config', 'data:/data'], networks=['isolated'])
        service['environment'].update(PUID='1000', PGID='1000')
        services[app] = service; volumes[app] = {}
    services['initialize'] = {'image': 'python:3.13.11-alpine3.23', 'network_mode': 'none', 'read_only': True,
        'cap_drop': ['ALL'], 'cap_add': ['CHOWN'], 'security_opt': ['no-new-privileges:true'],
        'entrypoint': ['python', '-'], 'volumes': ['data:/data']}
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        base = Path(temporary).resolve(); c = {'APPDATA_ROOT': str(base / 'appdata')}
        config = base / 'compose.json'
        config.write_text(json.dumps({'name': name, 'services': services, 'volumes': volumes,
                                      'networks': {'isolated': {'internal': True}}}))
        command = docker + ['compose', '-f', str(config)]
        def compose(*args, input=None, timeout=180):
            return subprocess.run(command + list(args), input=input, check=True, text=True, capture_output=True, timeout=timeout)
        def transport(config, stack, *args, **kwargs):
            assert stack == 'media' and args[:2] == ('exec', '-T') and args[2] in names
            return compose(*args, input=kwargs.get('stdin_text'), timeout=30).stdout
        def start():
            compose('up', '-d', '--force-recreate', *names)
            for app in names:
                ident = compose('ps', '--all', '-q', app).stdout.strip()
                state = json.loads(subprocess.check_output(docker + ['inspect', ident], text=True))[0]
                assert not state['HostConfig']['PortBindings'] and all(m['Type'] != 'bind' for m in state['Mounts'])
                assert set(state['NetworkSettings']['Networks']) == {name + '_isolated'}
                for attempt in range(120):
                    try:
                        if app != 'qbittorrent':
                            xml = compose('exec', '-T', app, 'cat', '/config/config.xml').stdout
                            folder = base / 'appdata' / app; folder.mkdir(parents=True, exist_ok=True)
                            h.atomic(folder / 'config.xml', xml, 0o600)
                            assert LocalAPI(c, app).request('GET', '/system/status')['version']
                        else:
                            compose('exec', '-T', app, 'curl', '--fail', '--silent', '--max-time', '3', 'http://127.0.0.1:8080/')
                        break
                    except (h.SafetyError, subprocess.CalledProcessError, AssertionError):
                        if attempt == 119: raise
                        time.sleep(1)
        try:
            script = 'import os\nfrom pathlib import Path\npaths=' + repr(['/data'] + ['/data/' + x for x in h.MEDIA_DIRS]) + '\n'
            script += 'for p in paths: Path(p).mkdir(parents=True,exist_ok=True)\nfor p in paths: os.chown(p,1000,1000)\n'
            compose('run', '--rm', '-T', 'initialize', input=script)
            with patch.object(h, 'compose', side_effect=transport):
                start()
                logs = compose('logs', '--no-color', 'qbittorrent').stdout
                logs = re.sub(r'\x1b\[[0-9;]*m', '', logs)
                matches = re.findall(r'temporary password is provided for this session:\s*(\S+)', logs)
                assert len(matches) == 1, 'Expected only a disposable first-run qBittorrent credential'
                qbit = LocalAPI(c, 'qbittorrent')
                qbit.login('admin', matches[0])
                password = secrets.token_urlsafe(24)
                qbit.request('POST', '/app/setPreferences', {'json': json.dumps({'web_ui_password': password})}, form=True, raw=True)
                qbit.logout(); qbit.login('admin', password)
                arrs = {app: LocalAPI(c, app) for app in ('radarr', 'sonarr')}; prowlarr = LocalAPI(c, 'prowlarr')
                paths.apply(qbit, arrs, paths.plan(qbit, arrs))
                reviewed = connections.plan(arrs, prowlarr, 'admin', password)
                connections.apply(arrs, prowlarr, 'admin', password, reviewed)
                qbit.logout(); start()
                qbit = LocalAPI(c, 'qbittorrent'); qbit.login('admin', password)
                arrs = {app: LocalAPI(c, app) for app in ('radarr', 'sonarr')}; prowlarr = LocalAPI(c, 'prowlarr')
                assert paths.plan(qbit, arrs) == []
                reviewed = connections.plan(arrs, prowlarr, 'admin', password)
                assert all(not x.create for x in reviewed[0])
                connections.apply(arrs, prowlarr, 'admin', password, reviewed)
                qbit.logout()
            print('PASS: native qBittorrent categories, arr roots/download clients and Prowlarr applications; reuse after recreation; no indexers, downloads or external network.')
        except Exception as error:
            diagnostic = Path(tempfile.gettempdir()) / (name + '.log')
            h.atomic(diagnostic, getattr(error, 'stderr', '') or str(type(error).__name__), 0o600)
            print('Private diagnostic: ' + str(diagnostic))
            raise
        finally: compose('down', '--volumes', '--remove-orphans')


if __name__ == '__main__': main()
