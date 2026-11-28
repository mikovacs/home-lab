"""Load protected file secrets inside Tribu without root or shell evaluation."""
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote


def environment(root=Path('/run/secrets')):
    values = {}
    for name in ('tribu-db-password', 'tribu-jwt-secret'):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing regular Tribu secret file')
        value = path.read_text().strip()
        if not re.fullmatch(r'[0-9a-f]{64}', value):
            raise ValueError('Tribu secrets must contain 64 lowercase hexadecimal characters')
        values[name] = value
    return {'DATABASE_URL': 'postgresql://tribu:' + quote(values['tribu-db-password'], safe='') + '@postgres:5432/tribu',
            'JWT_SECRET': values['tribu-jwt-secret']}


if __name__ == '__main__':
    try:
        os.umask(0o077)
        env = dict(os.environ, **environment())
        if len(sys.argv) < 2:
            raise ValueError('Missing Tribu startup command')
        os.execvpe(sys.argv[1], sys.argv[1:], env)
    except (OSError, ValueError):
        sys.exit('Tribu startup failed: check protected secrets and startup command')
