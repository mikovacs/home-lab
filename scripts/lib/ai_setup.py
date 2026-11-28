"""Explicit WebUI first-owner bootstrap and approved Ollama model operations."""
from pathlib import Path
import re
import sqlite3

import homelab as h

HEADER = '# Managed by HomeLab WebUI bootstrap\n'


def owner_count(c):
    database = Path(c['APPDATA_ROOT']) / 'webui/webui.db'
    h.require(not database.is_symlink(), 'WebUI database cannot be symlinked')
    if not database.exists(): return 0
    try:
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
            count = connection.execute('SELECT COUNT(*) FROM user').fetchone()[0]
    except sqlite3.DatabaseError:
        raise h.SafetyError('Cannot establish WebUI initialization state; no bootstrap credentials written') from None
    return count


def bootstrap(c, email, password):
    h.gates(c, 'ai')
    h.require(owner_count(c) == 0, 'WebUI already has users; first-owner bootstrap will not reset accounts')
    h.require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email), 'Invalid owner email')
    h.require(len(password) >= 14 and not any(x in password for x in ('\n', '\r', '\x00')), 'Invalid bootstrap password')
    path = Path(c['SECRETS_ROOT']) / 'webui-bootstrap.env'
    content = HEADER + 'WEBUI_ADMIN_EMAIL=' + email + '\nWEBUI_ADMIN_PASSWORD=' + password + '\n'
    h.require(not path.is_symlink() and (not path.exists() or path.read_text() == content),
              'Conflicting existing bootstrap file; no credentials overwritten')
    h.atomic(path, content, 0o600)
    h.compose(c, 'ai', '-f', h.ROOT / 'stacks/ai/bootstrap.example.yaml',
              'up', '-d', '--force-recreate', '--wait', '--wait-timeout', h.start_timeout(c), 'webui')


def cleanup(c):
    h.gates(c, 'ai')
    h.require(owner_count(c) > 0, 'No WebUI owner found; keep recovery material and inspect bootstrap')
    path = Path(c['SECRETS_ROOT']) / 'webui-bootstrap.env'
    h.require(not path.is_symlink() and (not path.exists() or path.read_text().startswith(HEADER)),
              'Unmanaged bootstrap file; explicit manual review required')
    if path.exists(): path.unlink()
    if (Path(c['SECRETS_ROOT']) / 'ai-oidc.json').is_file():
        from startup import wait_for_provider
        wait_for_provider(c, 'ai')
    # Recreate even when a previous cleanup removed the file then lost Docker access.
    h.compose(c, 'ai', 'up', '-d', '--force-recreate', '--wait', '--wait-timeout', h.start_timeout(c), 'webui')


def model(c, name, download=False):
    h.gates(c, 'ai')
    h.require(re.fullmatch(r'[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9._-]+', name), 'Choose a reviewed Ollama model with an explicit tag')
    if download:
        h.compose(c, 'ai', 'exec', '-T', 'ollama', 'ollama', 'pull', name)
    # Show verifies installation; inference uses a fixed harmless prompt, no personal data.
    h.compose(c, 'ai', 'exec', '-T', 'ollama', 'ollama', 'show', name)
    h.compose(c, 'ai', 'exec', '-T', 'ollama', 'ollama', 'run', name, 'Reply with the single word READY.')
