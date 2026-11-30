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
        service['volumes'] = ['data:/pb_data', 'config:/pinn_konfig']
        definition['volumes'] = {k: {'driver': 'local', 'driver_opts': {
            'type': 'tmpfs', 'device': 'tmpfs', 'o': 'uid=1000,gid=1000,mode=0700'}} for k in ('data', 'config')}
        compose_file = root / 'compose.json'
        compose_file.write_text(json.dumps(definition))
        command = ['docker', 'compose', '-p', name, '-f', str(compose_file)]
        try:
            subprocess.run(command + ['up', '-d', '--wait', '--wait-timeout', '180'], check=True, env=env)
            subprocess.run(command + ['exec', '-T', 'family', 'sh', '-ec',
                                      'test "$(id -u)" = 1000 && test -s /pb_data/data.db'], check=True)
            print('Isolated Pinn startup, database creation and health check passed.')
        finally:
            subprocess.run(command + ['down', '--volumes', '--remove-orphans'], check=True, env=env)


if __name__ == '__main__':
    main()
