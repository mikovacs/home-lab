"""Private iCloud SMTP configuration; saving never sends mail or deploys services."""
from pathlib import Path
import re

import homelab as h


def address(value):
    h.require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}', value),
              'Use one plain email address')
    return value


def settings(username, sender, password):
    address(username); address(sender)
    h.require(re.fullmatch(r'[a-z]{4}(?:-[a-z]{4}){3}', password or ''), 'Use an Apple app-specific password')
    return {'AUTHENTIK_EMAIL__HOST': 'smtp.mail.me.com', 'AUTHENTIK_EMAIL__PORT': '587',
            'AUTHENTIK_EMAIL__USE_TLS': 'true', 'AUTHENTIK_EMAIL__USE_SSL': 'false',
            'AUTHENTIK_EMAIL__TIMEOUT': '30', 'AUTHENTIK_EMAIL__USERNAME': username,
            'AUTHENTIK_EMAIL__FROM': sender, 'AUTHENTIK_EMAIL__PASSWORD': password}


def save(c, username, sender, password):
    values = settings(username, sender, password)
    root = Path(c['SECRETS_ROOT'])
    h.require(root.is_dir() and root.resolve() == root and root.stat().st_mode & 0o077 == 0,
              'SMTP settings require the canonical private secrets directory')
    path = root / 'authentik-email.env'
    h.require(not path.is_symlink(), 'SMTP configuration cannot be a symlink')
    content = ''.join(key + '=' + value + '\n' for key, value in values.items())
    if path.exists():
        h.require(path.stat().st_mode & 0o077 == 0 and path.read_text() == content,
                  'Existing SMTP settings differ; review credential rotation manually')
        return
    h.atomic(path, content, 0o600)
