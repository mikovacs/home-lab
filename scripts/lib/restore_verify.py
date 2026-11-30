"""Verify staged databases using private disposable copies, never production paths."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid

import homelab as h


def staged(c, target, yuvomi_only=False):
    root = Path(target)
    base = Path(c['RUNTIME_ROOT']) / 'restore'
    h.require(root.is_absolute() and root.resolve() == root and base in root.parents and root.is_dir(),
              'Select a canonical existing staging directory below RUNTIME_ROOT/restore')
    if yuvomi_only:
        root = root / Path(c['APPDATA_ROOT']).relative_to('/') / 'yuvomi-data'
        h.require(root.resolve() == root and root.is_dir(), 'Missing or symlinked staged Yuvomi data directory')
    h.require(not any(p.is_symlink() for p in root.rglob('*')), 'Staged verification refuses symlinks')
    return root


def yuvomi_check(database, c, data_dir):
    key = data_dir / '.secrets/DB_ENCRYPTION_KEY'
    h.require(database.stat().st_size > 0, 'Staged Yuvomi database is empty')
    h.require(key.is_file(), 'Staged Yuvomi encryption key is missing')
    image = h.compose(c, 'family', 'config', '--images', capture=True).strip()
    script = """const fs = require('node:fs');
const db = require('better-sqlite3-multiple-ciphers')('/check/yuvomi.db', {fileMustExist: true});
const key = fs.readFileSync('/check/key', 'utf8').trim();
db.pragma("cipher = 'sqlcipher'");
db.pragma(`key="x'${Buffer.from(key).toString('hex')}'"`);
const rows = db.pragma('integrity_check');
if (rows.length !== 1 || rows[0].integrity_check !== 'ok') process.exit(1);
db.close();"""
    with tempfile.TemporaryDirectory(prefix='homelab-yuvomi-check-') as temporary:
        scratch = Path(temporary)
        shutil.copyfile(key, scratch / 'key')
        (scratch / 'key').chmod(0o600)
        for suffix in ('', '-wal', '-shm'):
            source = database.with_name(database.name + suffix)
            if source.is_file(): shutil.copyfile(source, scratch / ('yuvomi.db' + suffix))
        subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
                        '--security-opt', 'no-new-privileges', '--user', f'{os.getuid()}:{os.getgid()}',
                        '--volume', f'{scratch}:/check', '--entrypoint', 'node', image, '-e', script],
                       check=True)


def sqlite_check(root, c=None):
    encrypted = 0
    appdata = root / Path(c['APPDATA_ROOT']).relative_to('/') if c else None
    data_dir = appdata / 'yuvomi-data' if appdata else None
    databases = []
    for path in root.rglob('*'):
        if not path.is_file(): continue
        with path.open('rb') as stream:
            signature = stream.read(16)
        if signature == b'SQLite format 3\x00': databases.append(path)
        elif data_dir and (path == data_dir / 'yuvomi.db' or
                           path.parent == appdata / 'yuvomi-backups' and path.match('yuvomi-backup-*.db')):
            yuvomi_check(path, c, data_dir)
            encrypted += 1
        elif path.suffix in ('.db', '.sqlite', '.sqlite3') and path.stat().st_size:
            raise h.SafetyError('Unrecognized database format in staging; inspect before declaring recovery successful')
    for path in databases:
        # Copy WAL alongside the database. Never open the staged original or ignore its WAL.
        with tempfile.TemporaryDirectory(prefix='homelab-sqlite-check-') as temporary:
            copy = Path(temporary) / 'database.sqlite'
            shutil.copyfile(path, copy)
            copy.chmod(0o600)
            for suffix in ('-wal', '-shm'):
                companion = Path(str(path) + suffix)
                if companion.is_file():
                    destination = Path(str(copy) + suffix)
                    shutil.copyfile(companion, destination)
                    destination.chmod(0o600)
            try:
                with sqlite3.connect(str(copy)) as connection:
                    connection.execute('PRAGMA query_only=ON')
                    rows = connection.execute('PRAGMA integrity_check').fetchall()
                    h.require(rows == [('ok',)], 'SQLite integrity check failed in disposable copy')
            except sqlite3.DatabaseError:
                raise h.SafetyError('SQLite verification failed in disposable copy') from None
    print(f'SQLite integrity passed for {len(databases) + encrypted} staged databases; no originals changed.')
    return len(databases) + encrypted


def postgres_check(c, root, database):
    h.require(database in ('authentik', 'n8n'), 'Choose authentik or n8n')
    # Restic preserves absolute path nesting beneath the staging root.
    dump = root / Path(c['RUNTIME_ROOT']).relative_to('/') / 'dumps' / (database + '.sql')
    h.require(dump.is_file() and dump.stat().st_size > 0, 'Expected staged logical dump is missing or empty')
    stack = {'authentik': 'identity', 'n8n': 'automation'}[database]
    definition = json.loads(h.compose(c, stack, 'config', '--format', 'json', capture=True))
    image = definition['services']['postgres']['image']
    h.require(image.startswith('postgres:') and image != 'postgres:latest', 'Use the matching pinned PostgreSQL image')
    name = 'homelab-restore-test-' + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix=name) as temporary:
        password = secrets.token_hex(32)
        environment = Path(temporary) / 'postgres.env'
        h.atomic(environment, 'POSTGRES_USER=' + database + '\nPOSTGRES_DB=' + database
                 + '\nPOSTGRES_INITDB_ARGS=--auth-local=trust --auth-host=scram-sha-256'
                 + '\nPOSTGRES_PASSWORD=' + password + '\nPGPASSWORD=' + password + '\n', 0o600)
        try:
            h.run(['docker', 'run', '-d', '--name', name, '--label', 'homelab.restore-test=' + name, '--network', 'none', '--read-only',
                   '--user', '70:70', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                   '--memory', '1g', '--cpus', '1', '--pids-limit', '128',
                   '--tmpfs', '/var/lib/postgresql/data:rw,uid=70,gid=70,mode=0700,size=768m',
                   '--tmpfs', '/var/run/postgresql:rw,uid=70,gid=70,mode=0700',
                   '--tmpfs', '/tmp:rw,mode=1777', '--env-file', environment, image], capture=True, timeout=120)
            for attempt in range(60):
                try:
                    h.run(['docker', 'exec', name, 'pg_isready', '-h', '127.0.0.1', '-U', database], capture=True,
                          stderr=subprocess.PIPE, timeout=5)
                    break
                except subprocess.CalledProcessError:
                    if attempt == 59: raise h.SafetyError('Disposable PostgreSQL did not become ready') from None
                    time.sleep(1)
            with dump.open() as source:
                h.run(['docker', 'exec', '-i', name, 'psql', '-X', '-v', 'ON_ERROR_STOP=1',
                       '-h', '127.0.0.1', '-U', database, '-d', database],
                      stdin=source, capture=True, stderr=subprocess.PIPE, timeout=300)
            output = h.run(['docker', 'exec', name, 'psql', '-X', '-At', '-h', '127.0.0.1',
                            '-U', database, '-d', database, '-c',
                            "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"],
                           capture=True, stderr=subprocess.PIPE, timeout=30)
            h.require(output.strip().isdigit() and int(output.strip()) > 0, 'Imported database has no public tables')
            try:
                h.run(['docker', 'exec', '-e', 'PGPASSWORD=invalid-restore-test', name, 'psql', '-X',
                       '-h', '127.0.0.1', '-U', database, '-d', database, '-c', 'SELECT 1'],
                      capture=True, stderr=subprocess.PIPE, timeout=30)
            except subprocess.CalledProcessError:
                pass
            else:
                raise h.SafetyError('Disposable database accepted an incorrect password')
            print(database + ': isolated SQL import and TCP password authentication passed.')
        finally:
            try:
                containers = json.loads(h.run(['docker', 'inspect', name], capture=True,
                                             stderr=subprocess.PIPE, timeout=15))
            except subprocess.CalledProcessError:
                containers = []
            if containers:
                h.require(len(containers) == 1 and containers[0].get('Config', {}).get('Labels', {}).get('homelab.restore-test') == name,
                          'Unexpected disposable container identity; cleanup refused')
                h.run(['docker', 'rm', '-f', containers[0]['Id']], capture=True, timeout=30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--yuvomi', action='store_true', help='Verify the staged Yuvomi database and key alone')
    mode.add_argument('--postgres', choices=('authentik', 'n8n'), help='Explicitly start one disposable database import test')
    args = parser.parse_args()
    c = h.config()
    root = staged(c, args.target, args.yuvomi)
    if args.postgres: postgres_check(c, root, args.postgres)
    elif args.yuvomi: yuvomi_check(root / 'yuvomi.db', c, root)
    else: sqlite_check(root, c)


if __name__ == '__main__':
    try: main()
    except (h.SafetyError, OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit('Staged database verification failed. No production databases were modified.') from None
