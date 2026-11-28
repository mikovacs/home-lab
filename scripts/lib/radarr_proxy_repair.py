"""Targeted legacy-release proxy repair; no release update or authentication changes."""
import argparse
from copy import deepcopy
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def patched(text, service, address):
    """Only insert the two reviewed fields into the existing base definitions."""
    ip = ipaddress.IPv4Address(address)
    require(ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified
                                  or ip.is_multicast), 'Expected private Docker IPv4')
    matches = list(re.finditer(r'^  ' + re.escape(service) + r':\n(?:(?!^  \S|^\S).*(?:\n|$))*', text, re.M))
    require(len(matches) == 1, 'Missing or ambiguous service block')
    match = matches[0]; block = match.group()
    if service == 'traefik':
        marker = '      proxy:\n'
        value = '        ipv4_address: ' + address + '\n'
        require(block.count(marker) == 1, 'Unexpected Traefik network layout')
        require('ipv4_address:' not in block or block.count(value) == 1, 'Existing static address conflicts')
    elif service == 'radarr':
        marker = '    environment:\n'
        value = '      RADARR__SERVER__TRUSTEDNETWORKS: ' + address + '/32\n'
        require(block.count(marker) == 1, 'Unexpected Radarr environment layout')
        require('RADARR__SERVER__TRUSTEDNETWORKS' not in block or block.count(value) == 1,
                'Existing trust override conflicts')
    else:
        raise RuntimeError('Unsupported service')
    if value not in block:
        block = block.replace(marker, marker + value, 1)
    return text[:match.start()] + block + text[match.end():]


def expected_model(before, service, address):
    result = deepcopy(before)
    target = result['services'][service]
    if service == 'traefik':
        target['networks']['proxy']['ipv4_address'] = address
    else:
        target.setdefault('environment', {})['RADARR__SERVER__TRUSTEDNETWORKS'] = address + '/32'
    return result


def command(args, **kwargs):
    result = subprocess.run(list(map(str, args)), text=True, capture_output=True, timeout=180, **kwargs)
    require(result.returncode == 0, 'Command failed; raw output withheld to protect credentials')
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--env', required=True, type=Path)
    parser.add_argument('--address', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    require(os.geteuid() == 0, 'Run with sudo')
    require(args.repo.is_absolute() and args.repo.resolve() == args.repo, 'Canonical checkout required')
    require(args.env.is_absolute() and args.env.resolve() == args.env, 'Canonical host environment required')
    os.environ['HOMELAB_ENV_FILE'] = str(args.env)
    sys.path.insert(0, str(args.repo / 'scripts/lib'))
    import homelab as h
    c = h.config()
    require(not c.get('TRAEFIK_PROXY_IP'), 'Use managed proxy overrides on newer releases; this tool repairs legacy base files')
    require(not (args.repo / 'stacks/infrastructure/proxy-address.yaml').exists(), 'Not a legacy checkout')
    runtime = Path(c['RUNTIME_ROOT'])
    require(runtime.resolve() == runtime and runtime.is_dir(), 'Canonical runtime required')
    lockpath = runtime / 'operation.lock'
    require(not lockpath.is_symlink(), 'Unsafe operation lock')
    with lockpath.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for stack in ('infrastructure', 'media'):
            h.gates(c, stack)
        targets = [('infrastructure', 'traefik'), ('media', 'radarr')]
        network = c['PROXY_NETWORK']
        def inspect(service, stack):
            name = 'homelab-' + stack + '-' + service + '-1'
            return json.loads(command(['docker', 'inspect', name]))[0]
        proxy = inspect('traefik', 'infrastructure')
        require(proxy['NetworkSettings']['Networks'][network]['IPAddress'] == args.address,
                'Requested IP differs from the actual proxy; stop and review')
        net = json.loads(command(['docker', 'network', 'inspect', network]))[0]
        require(net['Driver'] == 'bridge' and not net.get('EnableIPv6'), 'Only IPv4 bridge networks supported')
        require(any(ipaddress.ip_address(args.address) in ipaddress.ip_network(x['Subnet'])
                    for x in net['IPAM']['Config']), 'Proxy outside IPAM')
        require(all(peer['IPv4Address'].split('/')[0] != args.address or cid == proxy['Id']
                    for cid, peer in net['Containers'].items()), 'Address belongs to another container')
        env = dict(c, PATH=os.environ.get('PATH', '/usr/sbin:/usr/bin:/sbin:/bin'),
                   COMPOSE_PROFILES=','.join(h.configured_profiles(c)))
        plans = []
        for stack, service in targets:
            path = args.repo / 'stacks' / stack / 'compose.yaml'
            require(path.resolve() == path and path.is_file(), 'Canonical Compose file required')
            running = inspect(service, stack)
            labels = running['Config']['Labels']
            require(labels.get('com.docker.compose.project') == 'homelab-' + stack
                    and labels.get('com.docker.compose.service') == service
                    and labels.get('com.docker.compose.project.config_files') == str(path),
                    'Container was started with different files; preserve and review those overrides')
            text = path.read_text(); updated = patched(text, service, args.address)
            base = ['docker', 'compose', '--project-directory', path.parent, '--env-file', args.env]
            before = json.loads(command(base + ['-f', path, 'config', '--format', 'json'], env=env))
            require(before['services'][service]['image'] == running['Config']['Image'], 'Image drift; refuse version change')
            with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', dir=path.parent) as candidate:
                candidate.write(updated); candidate.flush()
                after = json.loads(command(base + ['-f', candidate.name, 'config', '--format', 'json'], env=env))
            require(after == expected_model(before, service, args.address), 'Unexpected Compose semantic changes')
            plans.append((path, text, updated, base, service))
        print('Reviewed: pin Traefik to', args.address, 'and trust only', args.address + '/32', 'in Radarr.')
        print('Only Traefik/Radarr will be recreated, using existing images; other services and authentication stay intact.')
        if not args.apply:
            print('Review only. Add --apply to execute this exact repair.'); return
        secrets = Path(c['SECRETS_ROOT'])
        require(secrets.resolve() == secrets and secrets.is_dir() and secrets.stat().st_mode & 0o077 == 0,
                'Private canonical backup root required')
        backup = Path(tempfile.mkdtemp(prefix='radarr-proxy-repair-', dir=secrets))
        for path, before, after, base, service in plans:
            require(path.read_text() == before, 'Compose changed after review')
            h.atomic(backup / (service + '-compose.yaml'), before, 0o600)
        print('Private source backups:', backup, flush=True)
        # Keep desired files in place on a partial failure; rerunning reconciles them.
        for path, before, after, base, service in plans:
            if before != after:
                h.atomic(path, after, path.stat().st_mode & 0o777)
        for path, before, after, base, service in plans:
            command(base + ['-f', path, 'up', '-d', '--no-deps', '--pull', 'never', '--no-build', service], env=env)
            print('Reconciled:', service, flush=True)
        proxy = inspect('traefik', 'infrastructure')
        radarr = inspect('radarr', 'media')
        require(proxy['NetworkSettings']['Networks'][network]['IPAddress'] == args.address
                and (proxy['NetworkSettings']['Networks'][network].get('IPAMConfig') or {}).get('IPv4Address') == args.address,
                'Proxy static address readback failed')
        require('RADARR__SERVER__TRUSTEDNETWORKS=' + args.address + '/32' in radarr['Config']['Env'],
                'Radarr effective trust readback failed')
        print('Persistent proxy and trust verified. Allow startup, rerun redirect diagnostics, then test fresh local/tunnel login/logout.')
        print('Legacy source now has a deliberate local hotfix. Preserve these backups; migrate to managed overrides before a later release update.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print('Stopped:', str(error) if isinstance(error, RuntimeError) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
