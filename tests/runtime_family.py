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
        service = definition['services']['yuvomi']
        service.pop('labels')
        (root / 'yuvomi-client-secret').write_text(uuid.uuid4().hex)
        if os.getuid():
            service['user'] = f'{os.getuid()}:{os.getgid()}'
        for volume in service['volumes']:
            directory = Path(volume['source'])
            directory.mkdir()
            directory.chmod(0o777)  # All test binds live below a private temporary root.
        compose_file = root / 'compose.json'
        compose_file.write_text(json.dumps(definition))
        command = ['docker', 'compose', '-p', name, '-f', str(compose_file)]
        try:
            subprocess.run(command + ['up', '-d', '--wait', '--wait-timeout', '180'], check=True, env=env)
            database = root / 'yuvomi-data/yuvomi.db'
            key = database.parent / '.secrets/DB_ENCRYPTION_KEY'
            initial_key = key.read_bytes()
            subprocess.run(command + ['up', '-d', '--force-recreate', '--wait'], check=True, env=env)
            subprocess.run(command + ['stop'], check=True, env=env)
            assert key.read_bytes() == initial_key
            os.environ['HOMELAB_ENV_FILE'] = str(h.ROOT / '.env.example')
            import restore_verify
            restore_verify.yuvomi_check(database, c, database.parent)
        except subprocess.CalledProcessError:
            subprocess.run(command + ['logs', '--tail', '30', 'yuvomi'], check=False)
            raise
        finally:
            subprocess.run(command + ['down', '--volumes', '--remove-orphans'], check=True, env=env)


if __name__ == '__main__':
    main()
