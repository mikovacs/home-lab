"""Opt-in single render-node discovery and persistent identity validation."""
import os
from pathlib import Path
import re
import stat
import subprocess

import homelab as h


def inspect(path, *, sysfs=Path('/sys/class/drm')):
    h.require(re.fullmatch(r'/dev/dri/renderD[0-9]+', path), 'Select one DRM render node, never a device directory')
    node = Path(path)
    h.require(not node.is_symlink() and node.exists(), 'Selected render node is missing or symlinked')
    details = node.stat()
    h.require(stat.S_ISCHR(details.st_mode) and os.major(details.st_rdev) == 226, 'Expected a DRM character device')
    device = (sysfs / node.name / 'device').resolve(strict=True)
    vendor = (device / 'vendor').read_text().strip()
    h.require(vendor in ('0x8086', '0x1002'), 'Only detected Intel/AMD VA-API devices are supported by this setup')
    return {'path': path, 'gid': str(details.st_gid), 'device': str(device), 'vendor': vendor}


def probe(path):
    observed = inspect(path)
    try:
        result = h.run(['vainfo', '--display', 'drm', '--device', path], capture=True, stderr=subprocess.PIPE)
    except (OSError, subprocess.CalledProcessError):
        raise h.SafetyError('VA-API probe failed; install/review the matching driver and vainfo before enabling acceleration') from None
    h.require('VAProfile' in result and 'VAEntrypoint' in result, 'VA-API did not report usable codec profiles')
    return observed, result


def validate(c):
    enabled = c.get('JELLYFIN_ACCELERATION', 'no')
    h.require(enabled in ('yes', 'no'), 'JELLYFIN_ACCELERATION must be yes or no')
    if enabled == 'no': return
    observed = inspect(c.get('DRI_PATH', ''))
    h.require(observed['gid'] == c.get('RENDER_GID') and observed['device'] == c.get('JELLYFIN_DRI_DEVICE'),
              'Render node identity/group changed; reprobe explicitly before media deployment')
