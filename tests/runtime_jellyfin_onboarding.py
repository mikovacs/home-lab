#!/usr/bin/env python3
"""Isolated native fresh setup and lost-acknowledgement recovery, with recreation."""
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
import jellyfin_setup as j
import app_configuration as limits
from media_setup import LocalAPI, NativeHTTPError


def main():
    name = 'homelab-jellyfin-onboard-' + secrets.token_hex(6)
    docker = ['docker', '--context', 'desktop-linux']
    env = {**os.environ, **h.config(example=True)}
    source = json.loads(subprocess.check_output(docker + ['compose', '--env-file', str(ROOT / '.env.example'),
        '-f', str(ROOT / 'stacks/media/compose.yaml'), 'config', '--format', 'json'], env=env, text=True))
    service = source['services']['jellyfin']
    for field in ('volumes', 'ports', 'networks', 'depends_on', 'profiles', 'labels'): service.pop(field, None)
    service.update(user='1000:1000', network_mode='none', volumes=[
        {'type': 'volume', 'source': 'config', 'target': '/config'},
        {'type': 'volume', 'source': 'cache', 'target': '/cache'},
        {'type': 'volume', 'source': 'media', 'target': '/data', 'read_only': True}])
    initialize = {'image': service['image'], 'network_mode': 'none', 'user': '0:0',
                  'cap_drop': ['ALL'], 'cap_add': ['CHOWN'], 'security_opt': ['no-new-privileges:true'],
                  'entrypoint': ['/bin/sh', '-c'], 'command': ['mkdir -p /data/media/movies /data/media/tv && chown 1000:1000 /config /cache'],
                  'volumes': [{**v, 'read_only': False} for v in service['volumes']]}
    # RAM-backed named volumes avoid depending on Docker Desktop disk capacity.
    # A keeper holds them mounted across application recreation; nothing survives cleanup.
    keeper = {'image': 'python:3.13.11-alpine3.23', 'network_mode': 'none', 'read_only': True,
              'cap_drop': ['ALL'], 'security_opt': ['no-new-privileges:true'], 'mem_limit': '32m',
              'command': ['python', '-c', 'import time; time.sleep(3600)'],
              'volumes': [{**v, 'read_only': True} for v in service['volumes']]}
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        base = Path(temporary).resolve(); secret_root = base / 'secrets'; secret_root.mkdir(mode=0o700)
        compose_file = base / 'compose.json'
        compose_file.write_text(json.dumps({'name': name, 'services': {'initialize': initialize, 'keeper': keeper, 'jellyfin': service},
            'volumes': {key: {'driver_opts': {'type': 'tmpfs', 'device': 'tmpfs', 'o': 'size=4g,mode=0755'}}
                        for key in ('config', 'cache', 'media')}}))
        command = docker + ['compose', '-f', str(compose_file)]
        def compose(*args, timeout=90):
            return subprocess.run(command + list(args), check=True, timeout=timeout, text=True, capture_output=True)
        c = {'SECRETS_ROOT': str(secret_root), 'LAN_IP': '192.168.20.2', 'LAN_CIDR': '192.168.20.0/24', 'TRAEFIK_PROXY_IP': '172.20.0.2'}
        owner_password = secrets.token_urlsafe(24) + 'A1!'; viewer_password = secrets.token_urlsafe(24) + 'B2!'
        def transport(config, stack, *args, **kwargs):
            assert stack == 'media' and args[:3] == ('exec', '-T', 'jellyfin')
            return subprocess.run(command + list(args), check=True, text=True, capture_output=True,
                                  input=kwargs.get('stdin_text'), timeout=30).stdout
        def start():
            print('Recreating isolated Jellyfin with retained test state...', flush=True)
            compose('up', '-d', '--force-recreate', 'jellyfin', timeout=180)
            container = compose('ps', '-q', 'jellyfin').stdout.strip()
            data = json.loads(subprocess.check_output(docker + ['inspect', container], text=True))[0]
            assert data['Config']['Labels']['com.docker.compose.project'] == name
            assert not data['HostConfig']['PortBindings'] and data['HostConfig']['NetworkMode'] == 'none'
            assert all(mount['Type'] != 'bind' for mount in data['Mounts'])
            assert next(mount for mount in data['Mounts'] if mount['Destination'] == '/data')['RW'] is False
            until = time.monotonic() + 120
            while time.monotonic() < until:
                try:
                    state = json.loads(subprocess.check_output(docker + ['inspect', container], text=True))[0]['State']
                    if state.get('Health', {}).get('Status') == 'healthy':
                        public = LocalAPI(c, 'jellyfin', anonymous=True).request('GET', '/System/Info/Public')
                        if isinstance(public.get('StartupWizardCompleted'), bool): return
                except (h.SafetyError, subprocess.CalledProcessError): pass
                time.sleep(1)
            raise AssertionError('Isolated Jellyfin readiness timed out')
        def anonymous(): return LocalAPI(c, 'jellyfin', anonymous=True)
        def admin():
            api = anonymous(); login = j.authenticate(api, 'owner', owner_password)
            return j.session(api, login['AccessToken'])
        def lost_ack(path, operation):
            original = LocalAPI.request; triggered = []
            def request(api, method, endpoint, *args, **kwargs):
                result = original(api, method, endpoint, *args, **kwargs)
                if method == 'POST' and endpoint == path and not triggered:
                    triggered.append(True); raise ConnectionError('Injected after native persistence')
                return result
            try:
                with patch.object(LocalAPI, 'request', request): operation()
            except ConnectionError: pass
            assert triggered, 'Expected write boundary was not exercised: ' + path
            start()
        try:
            compose('up', '-d', 'keeper', timeout=180)
            compose('run', '--rm', 'initialize', timeout=180)
            with patch.object(h, 'compose', side_effect=transport):
                start()
                lost_ack('/Startup/User', lambda: j.bootstrap(anonymous(), 'owner', owner_password))
                # The pinned server can mark startup complete when reopening a database
                # that already has its protected owner; that is valid reconciliation.
                if not anonymous().request('GET', '/System/Info/Public')['StartupWizardCompleted']:
                    lost_ack('/Startup/Complete', lambda: j.bootstrap(anonymous(), 'owner', owner_password))
                j.bootstrap(anonymous(), 'owner', owner_password)
                lost_ack('/Library/VirtualFolders', lambda: j.library_apply(admin(), j.library_plan(admin())))
                j.library_apply(admin(), j.library_plan(admin()))
                assert len(j.library_plan(admin()).existing) == 2
                lost_ack('/System/Configuration/network', lambda: j.network_apply(admin(), c, j.network_plan(admin(), c)))
                assert not j.network_plan(admin(), c).changes
                limits.jellyfin_apply(admin(), 10, limits.jellyfin_plan(admin(), 10))
                folders = admin().request('GET', '/Library/VirtualFolders'); library = folders[0]['ItemId']
                create = lambda: j.create_viewer(admin(), anonymous(), c, 'viewer', viewer_password, [library])
                lost_ack('/Users/New', create)
                viewer = next(x for x in admin().request('GET', '/Users') if x['Name'] == 'viewer')
                lost_ack('/Users/' + viewer['Id'] + '/Policy', create)
                lost_ack('/Users/Password', create)
                create()
                start()
                user = j.authenticate(anonymous(), 'viewer', viewer_password)
                policy = user['User']['Policy']
                assert not policy['IsAdministrator'] and not policy['EnableAllFolders'] and policy['EnabledFolders'] == [library]
                assert not policy['EnableContentDeletion'] and not policy['EnableRemoteAccess']
                viewer_api = j.session(anonymous(), user['AccessToken'])
                try: viewer_api.request('GET', '/System/Info/Storage')
                except NativeHTTPError as error: assert error.status == 403
                else: raise AssertionError('Viewer obtained administrative configuration')
                assert not list(secret_root.glob('*.pending'))
                assert not j.library_plan(admin()).missing
                assert not j.network_plan(admin(), c).changes
                assert admin().request('GET', '/System/Configuration')['RemoteClientBitrateLimit'] == 10_000_000
            print('PASS: isolated Jellyfin fresh owner/libraries/viewer, ambiguous writes, recreation, least-privilege readback and denied admin access.')
        except Exception:
            # Native diagnostics remain local and private; never print session responses.
            diagnostic = Path(tempfile.gettempdir()) / (name + '.log')
            h.atomic(diagnostic, compose('logs', '--no-color', 'jellyfin').stdout, 0o600)
            print('Private native diagnostics: ' + str(diagnostic), flush=True)
            raise
        finally:
            compose('down', '--volumes', '--remove-orphans', timeout=120)


if __name__ == '__main__': main()
