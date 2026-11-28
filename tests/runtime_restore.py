#!/usr/bin/env python3
"""Opt-in disposable PostgreSQL import test; no production data or host binds."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import restore_verify


def main():
    c = h.config(example=True)
    with tempfile.TemporaryDirectory(prefix='homelab-restore-smoke-') as temporary:
        root = Path(temporary)
        dump = root / Path(c['RUNTIME_ROOT']).relative_to('/') / 'dumps/authentik.sql'
        dump.parent.mkdir(parents=True)
        dump.write_text('CREATE TABLE smoke (id integer); INSERT INTO smoke VALUES (1);\n')
        # Use example interpolation only, never a real host environment or credentials.
        with patch.object(h, 'env_file', return_value=h.ROOT / '.env.example'):
            restore_verify.postgres_check(c, root, 'authentik')


if __name__ == '__main__':
    main()
