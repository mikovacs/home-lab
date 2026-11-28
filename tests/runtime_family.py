"""Disposable Family Hub startup/recreation; no host data, ports or shared networks."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import tribu_setup


def main():
    name = 'homelab-family-test-' + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        root = Path(temporary).resolve()
        c = h.config(example=True)
        c.update(REPO_ROOT=str(h.ROOT), SECRETS_ROOT=str(root), APPDATA_ROOT=str(root))
        for key in h.STACK_SECRETS['family']:
            h.atomic(root / key, secrets.token_hex(32) + '\n', 0o600)
        env = {**os.environ, **c}
        env.pop('COMPOSE_PROJECT_NAME', None)
        env.pop('COMPOSE_PROFILES', None)
        raw = subprocess.check_output(['docker', 'compose', '--env-file', str(h.ROOT / '.env.example'),
                                       '-f', str(h.ROOT / 'stacks/family/compose.yaml'),
                                       'config', '--format', 'json'], env=env, text=True)
        definition = json.loads(raw)
        definition['name'] = name
        definition['networks'] = {'db': {'internal': True}, 'app': {'internal': True}}
        for service in definition['services'].values():
            service['restart'] = 'no'
            service.pop('labels', None)
            service['networks'] = {key: {} for key in service['networks'] if key != 'proxy'}
        database = definition['services']['postgres']
        database['volumes'] = []
        database['tmpfs'] = ['/var/lib/postgresql/data:rw,uid=70,gid=70,mode=0700,size=256m']
        backend = definition['services']['backend']
        backend['volumes'] = [v for v in backend['volumes'] if v['target'] != '/backups']
        backend['tmpfs'].append('/backups:rw,uid=1000,gid=1000,mode=0700,size=64m')
        compose_file = root / 'compose.json'
        compose_file.write_text(json.dumps(definition))
        command = ['docker', 'compose', '-p', name, '-f', str(compose_file)]
        try:
            subprocess.run(command + ['up', '-d', '--wait', '--wait-timeout', '180'], check=True, env=env)
            subprocess.run(command + ['exec', '-T', 'backend', 'python', '-c',
                                      'import os; assert os.getuid() == 1000'], check=True, env=env)
            # Seed a synthetic owner through native HTTP; its token stays in memory/stdin.
            seed = r"""
import json, secrets, urllib.request
base = 'http://127.0.0.1:8000'
password = secrets.token_hex(24)
def request(path, data):
    req = urllib.request.Request(base + path, data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as response: return json.load(response)
request('/auth/register', dict(email='runtime@example.com', password=password, display_name='Runtime', family_name='Disposable'))
print(request('/auth/mobile-login', dict(email='runtime@example.com', password=password))['access_token'])
"""
            token = subprocess.check_output(command + ['exec', '-T', 'backend', 'python', '-c', seed], env=env, text=True).strip()
            class Native(tribu_setup.API):
                def request(self, method, path, data=None):
                    if path.endswith('/test'):
                        # Real Authentik and certificate acceptance are separate host tests.
                        return dict(ok=True, issuer=data['issuer'],
                                    authorization_endpoint='https://auth.example.com/application/o/authorize/',
                                    token_endpoint='https://auth.example.com/application/o/token/',
                                    jwks_uri='https://auth.example.com/application/o/family/jwks/')
                    raw = subprocess.check_output(command + ['exec', '-T', 'backend', 'python', '-c', tribu_setup.TRANSPORT],
                        input=json.dumps(dict(method=method, path=path, data=data, token=self.token)), env=env, text=True)
                    return json.loads(raw)
            native = Native(c, token)
            client = dict(clientId='disposable-client', clientSecret=secrets.token_hex(32))
            tribu_setup.apply(native, c['DOMAIN'], client, tribu_setup.plan(native, c['DOMAIN'], client))
            tribu_setup.apply(native, c['DOMAIN'], client, tribu_setup.plan(native, c['DOMAIN'], client))
            # Keep the disposable database running while application containers are recreated.
            subprocess.run(command + ['up', '-d', '--no-deps', '--force-recreate', '--wait',
                                      '--wait-timeout', '120', 'backend', 'family'], check=True, env=env)
            assert not tribu_setup.plan(native, c['DOMAIN'], client).changes
            print('Family Hub native OIDC API persistence (stub discovery), health and non-root startup passed before and after application recreation.')
        finally:
            subprocess.run(command + ['down', '--volumes', '--remove-orphans'], check=True, env=env)


if __name__ == '__main__':
    main()
