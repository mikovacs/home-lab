#!/usr/bin/env python3
"""Opt-in isolated pinned Kuma protocol smoke test. Never sends notifications."""
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import kuma_setup as k



def main():
    name = 'homelab-kuma-smoke-' + secrets.token_hex(6)
    docker = ['docker', '--context', 'desktop-linux']
    run = lambda args, **kwargs: subprocess.run(docker + args, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    password = secrets.token_urlsafe(32) + 'A1!'
    try:
        run(['run', '-d', '--name', name, '--label', 'homelab.test=kuma', '--network', 'none',
             '--read-only', '--tmpfs', '/app/data:rw,nosuid,nodev,size=256m', '--tmpfs', '/tmp:rw,nosuid,nodev,size=64m',
             '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--memory', '768m', '--cpus', '1',
             '-e', 'UPTIME_KUMA_DB_TYPE=sqlite', 'louislam/uptime-kuma:2.5.12'])
        def compose(c, stack, *args, **kwargs):
            assert stack == 'monitoring' and args[:3] == ('exec', '-T', 'kuma')
            return run(['exec', '-i', name, *args[3:]], input=kwargs.get('stdin_text')).stdout
        with patch.object(h, 'compose', side_effect=compose):
            for attempt in range(30):
                try:
                    k.API({}, 'fixture', password, bootstrap=True).snapshot()
                    break
                except h.SafetyError:
                    if attempt == 29: raise
                    time.sleep(1)
            k.API({}, 'fixture', password, bootstrap=True).snapshot()
            try: k.API({}, 'fixture', 'different-long-password-A1!', bootstrap=True).snapshot()
            except h.SafetyError: pass
            else: raise AssertionError('Existing owner password was replaced')
            api = k.API({}, 'fixture', password)
            assert not api.snapshot()['monitors']
            ids = k.apply(api, ['radarr', 'sonarr'], k.plan(api, ['radarr', 'sonarr']))
            assert len(ids) == 2
            assert k.apply(api, ['radarr', 'sonarr'], k.plan(api, ['radarr', 'sonarr'])) == ids
            catalog = k.health_catalog({'DOMAIN': 'lab.test', 'LAN_IP': '192.168.20.2'}, ['media', 'storage', 'automation'])
            names = list(catalog)
            health_ids = k.health_apply(api, catalog, names, k.health_plan(api, catalog, names))
            assert len(health_ids) == len(names)
            assert k.health_apply(api, catalog, names, k.health_plan(api, catalog, names)) == health_ids
            # SMTP/Resend delivery is deliberately mocked even in this isolated runtime test.
            # Save a fixture provider and exercise the real selected-monitor edit/readback.
            real_call = api.call
            def no_email(event, *args):
                if event == 'testNotification': return {'ok': True}
                return real_call(event, *args)
            api.call = no_email
            desired = k.resend('sender@example.test', 'recipient@example.test', 're_fixture_no_real_key')
            review = k.notification_plan(api, desired, ids[:1])
            k.notification_apply(api, desired, ids[:1], review)
            assert not api.snapshot()['monitors'][str(ids[1])]['notificationIDList']
            k.notification_apply(api, desired, ids[:1], k.notification_plan(api, desired, ids[:1]))
        print('Pinned Kuma runtime passed: fresh owner/retry/no reset, create, reuse, native login, selective notification assignment; no email/network access.')
    finally:
        check = subprocess.run(docker + ['inspect', name, '--format', '{{index .Config.Labels "homelab.test"}}'], text=True, capture_output=True)
        if check.returncode == 0 and check.stdout.strip() == 'kuma': run(['rm', '-f', name])


if __name__ == '__main__': main()
