"""Disposable Family Hub startup/recreation; no host data, ports or shared networks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h



def main():
    name = 'homelab-family-test-' + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        root = Path(temporary).resolve()
        c = h.config(example=True)
        c.update(REPO_ROOT=str(h.ROOT), SECRETS_ROOT=str(root), APPDATA_ROOT=str(root))
        env = {**os.environ, **c}
        env.pop('COMPOSE_PROJECT_NAME', None)
        env.pop('COMPOSE_PROFILES', None)
        raw = subprocess.check_output(['docker', 'compose', '--env-file', str(h.ROOT / '.env.example'),
                                       '-f', str(h.ROOT / 'stacks/family/compose.yaml'),
                                       'config', '--format', 'json'], env=env, text=True)
        definition = json.loads(raw)
        definition['name'] = name
        definition['networks'] = {'proxy': {'internal': True}}
        service = definition['services']['family']
        service.pop('labels')
        service['user'] = '1000:1000'
        service['volumes'] = [v for v in service['volumes'] if v['target'].startswith('/pb_hooks/')] + ['data:/pb_data', 'config:/pinn_konfig']
        definition['volumes'] = {k: {'driver': 'local', 'driver_opts': {
            'type': 'tmpfs', 'device': 'tmpfs', 'o': 'uid=1000,gid=1000,mode=0700'}} for k in ('data', 'config')}
        compose_file = root / 'compose.json'
        compose_file.write_text(json.dumps(definition))
        command = ['docker', 'compose', '-p', name, '-f', str(compose_file)]
        try:
            subprocess.run(command + ['up', '-d', '--wait', '--wait-timeout', '180'], check=True, env=env)
            subprocess.run(command + ['exec', '-T', 'family', 'sh', '-ec',
                                      'test "$(id -u)" = 1000 && test -s /pb_data/data.db'], check=True)
            def request(host, path, expected, data=None, token=None):
                args = ['curl', '-sS', '-w', '\n%{http_code}', '-H', 'Host: ' + host]
                if token:
                    args.extend(['-H', 'Authorization: ' + token])
                if data is not None:
                    args.extend(['-H', 'Content-Type: application/json', '--data', json.dumps(data)])
                output = subprocess.check_output(command + ['exec', '-T', 'family', *args,
                    'http://127.0.0.1:3000' + path], text=True)
                body, status = output.rsplit('\n', 1)
                if int(status) != expected:
                    raise AssertionError((path, status, expected))
                return json.loads(body) if body.startswith('{') else {}

            private = 'family.' + c['DOMAIN']
            public = 'pinn-members:3000'  # Tunnel backend authority after Traefik
            login = '/api/pinn/login'
            owner = {'hauptadmin': True, 'password': 'Admin'}
            admin = request(private, login, 200, owner)['token']
            request(public, login, 403, owner)
            request(public, '/_/', 403)
            request(public, '/api/pinn/familien', 403, token=admin)
            family = 'Test'
            password = uuid.uuid4().hex
            request(private, '/api/pinn/familien/create', 200,
                    {'name': family, 'adminName': 'Owner', 'adminPassword': password}, admin)
            request(public, login, 403, {'familie': family, 'username': 'Owner', 'password': password})
            request(private, '/api/pinn/users/create', 200,
                    {'familie': family, 'username': 'Member', 'password': password}, admin)
            member = request(public, login, 200,
                             {'familie': family, 'username': 'Member', 'password': password})['token']
            request(public, '/api/pinn/bereiche', 200, {}, member)
            item = {'id': 'demo-item', 'name': 'Milk'}
            request(public, '/api/pinn/bereiche/speichern', 200,
                    {'bereich': 'einkauf', 'data': {'shoppingItems': [item]}}, member)
            areas = request(public, '/api/pinn/bereiche', 200, {}, member)['bereiche']
            shopping = next(area for area in areas if area['name'] == 'einkauf')
            assert shopping['data']['shoppingItems'][0]['name'] == 'Milk'
            request(public, '/api/pinn/users/create', 403, {}, member)
            print('Pinn member login and shared data access passed; private admin login succeeded and public admin operations were denied.')
        finally:
            subprocess.run(command + ['down', '--volumes', '--remove-orphans'], check=True, env=env)


if __name__ == '__main__':
    main()
