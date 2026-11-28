"""Install a checksum-reviewed, version-matched host agent without Docker authority."""
import hashlib
import os
from pathlib import Path
import platform
import pwd
import re
import struct
import tarfile
import tempfile

import homelab as h

ACCOUNT = 'homelab-beszel'
MARKER = '# Managed by HomeLab Beszel agent\n'


def version():
    source = (h.ROOT / 'stacks/monitoring/compose.yaml').read_text()
    found = re.findall(r'image: henrygd/beszel:([0-9]+\.[0-9]+\.[0-9]+)', source)
    h.require(len(found) == 1, 'Expected one pinned Beszel hub version')
    return found[0]


def archive_binary(path, checksum, machine=None):
    path = Path(path)
    h.require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024 * 1024,
              'Select a regular bounded official agent archive')
    h.require(re.fullmatch(r'[a-fA-F0-9]{64}', checksum), 'Provide the official release SHA256')
    with path.open('rb') as stream: digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    h.require(digest == checksum.lower(), 'Agent archive checksum differs from the reviewed release')
    with tarfile.open(path, 'r:gz') as archive:
        members = archive.getmembers()
        h.require(all(not x.issym() and not x.islnk() and not x.isdev() for x in members), 'Agent archive contains forbidden entries')
        binaries = [x for x in members if x.isfile() and x.name in ('beszel-agent', './beszel-agent')]
        h.require(len(binaries) == 1 and 20 <= binaries[0].size <= 64 * 1024 * 1024, 'Expected one bounded agent binary')
        binary = archive.extractfile(binaries[0]).read()
    architecture = machine or platform.machine()
    expected = {'x86_64': 62, 'aarch64': 183}.get(architecture)
    h.require(expected and binary[:6] == b'\x7fELF\x02\x01' and struct.unpack('<H', binary[18:20])[0] == expected,
              'Agent binary does not match the supported Linux host architecture')
    return binary


def unit(c, executable):
    folder = Path(c['RUNTIME_ROOT']) / 'beszel/agent'
    return MARKER + f'''[Unit]
Description=HomeLab socket-only Beszel host agent
After=network-online.target
Wants=network-online.target
RequiresMountsFor={folder}
[Service]
User={ACCOUNT}
Group={ACCOUNT}
ExecStart={executable}
Restart=on-failure
RestartSec=10
UMask=0077
Environment=LISTEN={folder}/beszel.sock
Environment=NETWORK=unix
Environment=DATA_DIR={folder}
Environment=DOCKER_HOST=
Environment=DOCKER_IMAGE_CHECK=false
Environment=KEY_FILE=%d/key
Environment=TOKEN_FILE=%d/token
LoadCredential=key:{c['SECRETS_ROOT']}/beszel-agent-key
LoadCredential=token:{c['SECRETS_ROOT']}/beszel-agent-token
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX AF_NETLINK
InaccessiblePaths=-/run/docker.sock -/var/run/docker.sock
ReadWritePaths={folder}
MemoryMax=256M
TasksMax=64
[Install]
WantedBy=multi-user.target
'''


def install(c, archive, checksum, key, token, *, binary_root=Path('/usr/local/lib/homelab/beszel'),
            unit_root=Path('/etc/systemd/system')):
    h.root_only()
    release = version()
    binary = archive_binary(archive, checksum)
    h.require(key.startswith('ssh-ed25519 ') and '\n' not in key and '\r' not in key, 'Use the hub-generated SSH public key')
    h.require(token and not any(x.isspace() for x in token), 'Use the hub-generated agent token')
    destination = binary_root / release / 'beszel-agent'
    target = unit_root / 'homelab-beszel-agent.service'
    folder = Path(c['RUNTIME_ROOT']) / 'beszel/agent'
    content = unit(c, destination)
    h.require(folder.parent.is_dir(), 'Prepare the monitoring runtime directory first')
    for path in (destination, target, folder):
        h.require(path.resolve() == path, 'Agent destination cannot contain symlinks')
    h.require(not target.exists() or target.read_text().startswith(MARKER), 'Existing unmanaged agent unit; no overwrite')
    h.require(not destination.exists() or destination.read_bytes() == binary, 'Existing versioned agent binary differs')
    for filename, value in (('beszel-agent-key', key), ('beszel-agent-token', token)):
        secret = Path(c['SECRETS_ROOT']) / filename
        h.require(not secret.is_symlink() and (not secret.exists() or secret.read_text().strip() == value),
                  'Existing agent credential conflicts; no silent rotation')
    try: identity = pwd.getpwnam(ACCOUNT)
    except KeyError: identity = None
    if identity:
        h.require(identity.pw_uid > 0 and identity.pw_shell in ('/usr/sbin/nologin', '/sbin/nologin'), 'Existing agent identity is not a dedicated non-login user')
        h.require(os.getgrouplist(ACCOUNT, identity.pw_gid) == [identity.pw_gid], 'Agent account must have no supplementary groups')
    h.require(not folder.exists() or identity and folder.is_dir() and folder.stat().st_uid == identity.pw_uid
              and folder.stat().st_mode & 0o077 == 0, 'Existing agent data directory has conflicting ownership or permissions')
    if identity is None:
        h.run(['useradd', '--system', '--user-group', '--no-create-home', '--shell', '/usr/sbin/nologin', ACCOUNT])
        identity = pwd.getpwnam(ACCOUNT)
    if not folder.exists():
        folder.mkdir(mode=0o700)
        os.chown(folder, identity.pw_uid, identity.pw_gid)
    destination.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
    if not destination.exists():
        fd, temporary = tempfile.mkstemp(dir=destination.parent)
        try:
            with os.fdopen(fd, 'wb') as stream: stream.write(binary)
            os.chmod(temporary, 0o755)
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
    # Verify the reviewed executable's version before installing its boot unit.
    observed = h.run([destination, '--version'], capture=True)
    h.require(re.search(r'(?<![0-9.])' + re.escape(release) + r'(?![0-9.])', observed), 'Agent version differs from the pinned hub')
    for filename, value in (('beszel-agent-key', key), ('beszel-agent-token', token)):
        h.atomic(Path(c['SECRETS_ROOT']) / filename, value + '\n', 0o600)
    h.atomic(target, content, 0o644)
    h.run(['systemctl', 'daemon-reload'])
    print('Versioned agent installed; no service enabled or restarted. Hub socket: /beszel_socket/agent/beszel.sock')
