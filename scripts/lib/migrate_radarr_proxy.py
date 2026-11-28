"""Record an exact legacy proxy hotfix for a later compatible source update."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import releases as r


def values(path):
    result = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.partition('=')
        r.need(sep and key not in result, 'Malformed or duplicate host setting')
        result[key] = value
    return result


def atomic(path, content):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(content); out.flush(); os.fsync(out.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', required=True, type=Path)
    parser.add_argument('--address', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    r.need(os.geteuid() == 0, 'Run with sudo')
    state_dir = args.state_dir
    r.need(state_dir.is_absolute() and state_dir.resolve() == state_dir, 'Canonical state directory required')
    with r.installation_lock(state_dir):
        state = json.loads((state_dir / 'release.json').read_text())
        target = Path(state['target'])
        r.need(target.resolve() == target and state['schema'] == 2, 'Recorded canonical asset checkout required')
        r.need(not (state_dir / 'release-pending.json').exists(), 'Resolve the interrupted source switch first')
        receipt = r.proxy_migration_receipt(state, args.address)
        host = state_dir / 'host.env'
        r.need(host.resolve() == host and host.stat().st_mode & 0o077 == 0, 'Private canonical host.env required')
        original = host.read_text(); c = values(host)
        r.need(c.get('TRAEFIK_PROXY_IP', '') in ('', args.address), 'Existing external proxy pin conflicts')
        runtime = Path(c['RUNTIME_ROOT']); secrets = Path(c['SECRETS_ROOT'])
        r.need(runtime.resolve() == runtime and secrets.resolve() == secrets
               and secrets.stat().st_mode & 0o077 == 0, 'Canonical runtime and private secrets directory required')
        lockfile = runtime / 'operation.lock'
        r.need(not lockfile.is_symlink(), 'Unsafe operation lock')
        with lockfile.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # This exact cache was created by the legacy repair's Python import.
            # Preserve it outside source, never accept other untracked source files.
            cache = target / 'scripts/lib/__pycache__/homelab.cpython-313.pyc'
            actual = r.source_manifest(target, state_dir)
            rel = cache.relative_to(target).as_posix()
            if rel in actual and rel not in state['files']:
                r.need(set(actual) - set(state['files']) == {rel}, 'Unexpected files beyond the identified import cache')
                # Verify all source changes with the sole cache omitted, before moving anything.
                r.verify_proxy_hotfix(target, state_dir, state, args.address,
                                      manifest={k: v for k, v in actual.items() if k != rel})
            else:
                r.verify_proxy_hotfix(target, state_dir, state, args.address)
            result = subprocess.run(['docker', 'inspect', 'homelab-infrastructure-traefik-1', 'homelab-media-radarr-1'],
                                    text=True, capture_output=True, timeout=30)
            r.need(result.returncode == 0, 'Cannot inspect running proxy/Radarr; output withheld')
            proxy, radarr = json.loads(result.stdout)
            connection = proxy['NetworkSettings']['Networks'][c['PROXY_NETWORK']]
            r.need(connection['IPAddress'] == args.address
                   and (connection.get('IPAMConfig') or {}).get('IPv4Address') == args.address,
                   'Running Traefik is not pinned to the reviewed address')
            r.need('RADARR__SERVER__TRUSTEDNETWORKS=' + args.address + '/32' in radarr['Config']['Env'],
                   'Running Radarr does not use the reviewed single-proxy trust')
            receipt_path = state_dir / 'radarr-proxy-migration.json'
            r.need(not receipt_path.is_symlink(), 'Unsafe receipt destination')
            if receipt_path.exists():
                r.need(json.loads(receipt_path.read_text()) == receipt, 'Existing migration receipt conflicts')
                r.clean_source(target, state['repository'], state_dir, state)
                print('Migration already prepared and revalidated; no changes.'); return
            print('Verified exact hotfix, original release hashes, running static IP and effective /32 trust.')
            if not args.apply:
                print('Review only; --apply saves external configuration and preserves the identified cache.'); return
            backup = Path(tempfile.mkdtemp(prefix='proxy-migration-', dir=secrets))
            atomic(backup / 'host.env', original)
            for name in ('release.json',):
                atomic(backup / name, (state_dir / name).read_text())
            for stack in ('infrastructure', 'media'):
                atomic(backup / (stack + '-compose.yaml'), (target / 'stacks' / stack / 'compose.yaml').read_text())
            if rel in actual and rel not in state['files']:
                r.need(hashlib.sha256(cache.read_bytes()).hexdigest() == actual[rel]['sha256'], 'Cache changed after review')
                cache.rename(backup / cache.name)
            r.verify_proxy_hotfix(target, state_dir, state, args.address)
            r.need(host.read_text() == original, 'Host configuration changed after review')
            lines = original.splitlines()
            if 'TRAEFIK_PROXY_IP' in c:
                lines = ['TRAEFIK_PROXY_IP=' + args.address if line.startswith('TRAEFIK_PROXY_IP=') else line for line in lines]
            else:
                lines.append('TRAEFIK_PROXY_IP=' + args.address)
            atomic(host, '\n'.join(lines) + '\n')
            r.write_json(receipt_path, receipt)
            r.clean_source(target, state['repository'], state_dir, state)
            print('Migration prepared. Private backup:', backup)
            print('Running services and legacy Compose hotfix remain unchanged. No release was installed.')
            print('Use the NEW published installer for the next update; the old installed launcher cannot recognize this receipt.')


if __name__ == '__main__':
    try:
        main()
    except (r.InstallError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error) if isinstance(error, r.InstallError) else 'Migration stopped: ' + type(error).__name__)
