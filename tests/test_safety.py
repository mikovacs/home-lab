import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/lib'))
import homelab as h


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name).resolve()
        self.c=h.config(example=True)
        self.c['HOMELAB_CONFIG_DIR'] = str(self.base / 'host-config')
        for name in ('APPDATA_ROOT','SECRETS_ROOT','RUNTIME_ROOT','DATA_ROOT','MEDIA_ROOT'):
            self.c[name]=str(self.base/name.lower())
        self.c.update(REPO_ROOT=str(h.ROOT),LAN_IP='10.2.3.4',DOMAIN='lab.test',
                      MEDIA_UUID='abcd-1234',DATA_UUID='dcba-4321',IDENTITY_READY='yes',MIN_MEDIA_FREE_GIB='0')
        self.c['RESTIC_REPOSITORY']=self.c['DATA_ROOT']+'/backups/restic'
        self.secret=Path(self.c['SECRETS_ROOT'])
        self.secret.mkdir(mode=0o700)

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_host_selected_optional_profiles_reach_compose(self):
        for configured in ('', 'bazarr', 'admin', 'bazarr,admin'):
            self.c['COMPOSE_PROFILES'] = configured
            with patch.dict(os.environ, {'COMPOSE_PROFILES': '*,tunnel,terminal',
                                         'COMPOSE_PROJECT_NAME': 'wrong-project'}), \
                 patch.object(h, 'run') as run:
                for command in ('up', 'stop', 'ps', 'start'):
                    h.compose(self.c, 'media', command)
            for call in run.call_args_list:
                self.assertEqual(call.kwargs['env']['COMPOSE_PROFILES'], configured)
                self.assertNotIn('COMPOSE_PROJECT_NAME', call.kwargs['env'])
        for invalid in ('*', 'tunnel', 'terminal', 'admin,bazarr,tunnel', 'admin,admin', 'admin,'):
            self.c['COMPOSE_PROFILES'] = invalid
            with self.subTest(invalid=invalid), patch.object(h, 'run') as run:
                with self.assertRaises(h.SafetyError): h.compose(self.c, 'media', 'up')
                run.assert_not_called()

    def test_data_stack_startup_never_runs_compose_with_missing_mount(self):
        for stack in ('storage', 'management', 'ai'):
            with self.subTest(stack=stack), patch.object(h, 'need_secrets'), \
                 patch.object(h, 'mounted', side_effect=h.SafetyError('wrong UUID')), \
                 patch.object(h, 'compose') as compose:
                with self.assertRaises(h.SafetyError): h.deploy(self.c, stack)
                compose.assert_not_called()

    def test_boot_waits_for_operation_lock_but_manual_deploy_fails_fast(self):
        import fcntl
        Path(self.c['RUNTIME_ROOT']).mkdir()
        for wait in (False, True):
            args = ['homelab.py', 'deploy', '--stack', 'ai'] + (['--wait-lock'] if wait else [])
            with patch.object(sys, 'argv', args), patch.object(h, 'config', return_value=self.c), \
                 patch.object(h, 'deploy'), patch.object(fcntl, 'flock') as flock:
                h.main()
            self.assertEqual(flock.call_args.args[1], fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))

    def test_systemd_install_binds_stacks_to_correct_mount_and_never_enables_ai(self):
        import install_systemd
        self.c['LAN_INTERFACE'] = 'eno1'
        writes = {}
        def run(args, **kwargs):
            self.assertEqual(args[0], 'systemd-escape' if '--path' in args else 'systemctl')
            if '--path' in args:
                return 'media.mount' if args[-1] == self.c['MEDIA_ROOT'] else 'data.mount'
            self.assertEqual(args, ['systemctl', 'daemon-reload'])
        with patch.object(h, 'root_only'), \
             patch.object(h, 'run', side_effect=run), \
             patch.object(h, 'atomic', side_effect=lambda path, content, mode: writes.update({path.name: content})):
            install_systemd.install_units(self.c, target=self.base / 'units')
        for stack in ('media', 'storage', 'management', 'ai'):
            unit = writes[f'homelab-{stack}.service']
            self.assertIn('BindsTo=' + ('media.mount' if stack == 'media' else 'data.mount'), unit)
            self.assertIn(f'deploy --stack {stack} --wait-lock', unit)
            self.assertIn('Environment=HOMELAB_ENV_FILE=', unit)
            self.assertIn('TimeoutStartSec=1860', unit)
            self.assertIn('PartOf=docker.service', unit)
            self.assertIn('WantedBy=multi-user.target docker.service', unit)
            self.assertNotIn('@', unit)
        self.assertIn('homelab-management.service', writes['homelab-ai.service'])
        dropin = writes['20-homelab-network.conf']
        self.assertIn('ExecStartPre=/usr/bin/env HOMELAB_ENV_FILE=', dropin)
        self.assertIn('homelab.py network-ready', dropin)
        self.assertIn('TimeoutStartSec=480', dropin)
        self.assertNotIn('ExecStart=', dropin)

    def test_dockge_discovery_preserves_source_and_project_names(self):
        runtime=Path(self.c['RUNTIME_ROOT']);runtime.mkdir()
        source=self.base/'source';source.mkdir()
        self.c['REPO_ROOT']=str(source)
        host=self.base/'host.env';host.write_text('DOMAIN=lab.test\n')
        for stack in h.STACKS:
            folder=source/'stacks'/stack;folder.mkdir(parents=True)
            (folder/'compose.yaml').write_text('name: homelab-'+stack+'\n')
            (folder/'.env').symlink_to(host)
        h.render_dockge_stacks(self.c)
        view=runtime/'dockge-stacks'
        before={p.name:p.lstat().st_ino for p in view.iterdir()}
        h.render_dockge_stacks(self.c)
        self.assertEqual(before,{p.name:p.lstat().st_ino for p in view.iterdir()})
        self.assertEqual(set(before),{'homelab-'+s for s in h.STACKS})
        for stack in h.STACKS:
            alias=view/('homelab-'+stack)
            self.assertEqual((alias/'.env').resolve(),host)
            self.assertEqual((alias/'compose.yaml').stat().st_ino,
                             (source/'stacks'/stack/'compose.yaml').stat().st_ino)
        # A release directory replacement must be followed by the same links.
        source.rename(self.base/'previous-source')
        for stack in h.STACKS:
            folder=source/'stacks'/stack;folder.mkdir(parents=True)
            (folder/'compose.yaml').write_text('new release\n')
        self.assertEqual((view/'homelab-media'/'compose.yaml').read_text(),'new release\n')

    def test_dockge_discovery_rejects_conflicts_without_replacing_them(self):
        runtime=Path(self.c['RUNTIME_ROOT']);runtime.mkdir()
        view=runtime/'dockge-stacks';view.mkdir()
        conflict=view/'homelab-media'
        conflict.write_text('operator file')
        with self.assertRaises(h.SafetyError):h.render_dockge_stacks(self.c)
        self.assertEqual(conflict.read_text(),'operator file')
        self.assertEqual(list(view.iterdir()),[conflict])
        conflict.unlink();conflict.symlink_to(self.base/'wrong-target')
        with self.assertRaises(h.SafetyError):h.render_dockge_stacks(self.c)
        self.assertEqual(conflict.readlink(),self.base/'wrong-target')
        conflict.unlink();view.rmdir();view.symlink_to(self.base/'elsewhere')
        with self.assertRaises(h.SafetyError):h.render_dockge_stacks(self.c)

    def test_deploy_recreates_containers_to_refresh_source_and_storage_binds(self):
        with patch.object(h,'gates'), patch.object(h,'compose') as compose, patch.object(h,'health'):
            h.deploy(self.c,'infrastructure')
        up=next(c.args for c in compose.call_args_list if 'up' in c.args)
        self.assertIn('--force-recreate',up)
        self.assertEqual(up[up.index('--wait-timeout')+1],self.c['STACK_START_TIMEOUT'])

    def test_paths_reject_root_relative_overlap_and_symlink(self):
        for bad in ('/','relative','/mnt/../etc','/srv/has space','/etc'):
            with self.subTest(bad=bad),self.assertRaises(h.SafetyError):h.safe_path(bad)
        self.c['APPDATA_ROOT']=self.c['MEDIA_ROOT']+'/app'
        with self.assertRaises(h.SafetyError):h.validate_paths(self.c)
        (self.base/'real').mkdir();(self.base/'link').symlink_to(self.base/'real')
        with self.assertRaises(h.SafetyError):h.safe_path(str(self.base/'link'))

    def test_environment_is_never_shell_evaluated(self):
        p=self.base/'config'
        p.write_text('DOMAIN=$(touch /tmp/should-not-exist)\n')
        with self.assertRaises(h.SafetyError):h.read_env(p)

    def test_missing_mount_prevents_docker_mutation(self):
        with patch.object(h,'need_secrets'),patch.object(h,'mounted',side_effect=h.SafetyError('missing')),patch.object(h,'compose') as compose:
            with self.assertRaises(h.SafetyError):h.deploy(self.c,'media')
            compose.assert_not_called()

    def test_wrong_uuid_and_non_exact_mount_rejected(self):
        for item in [{'target':self.c['MEDIA_ROOT'],'uuid':'wrong','fstype':'ext4','options':'rw'},
                     {'target':'/mnt','uuid':self.c['MEDIA_UUID'],'fstype':'ext4','options':'rw'}]:
            with patch.object(h,'run',return_value=json.dumps({'filesystems':[item]})):
                with self.assertRaises(h.SafetyError):h.mounted(self.c['MEDIA_ROOT'],self.c['MEDIA_UUID'],media=True)

    def test_missing_secret_prevents_start(self):
        with patch.object(h,'compose') as compose:
            with self.assertRaises(h.SafetyError):h.deploy(self.c,'automation')
            compose.assert_not_called()

    def test_secrets_reject_group_read_and_write_permissions(self):
        for name in h.STACK_SECRETS['automation']:
            file=self.secret/name;file.write_text('temporary-only-secret');file.chmod(0o600)
        h.need_secrets(self.c,'automation')
        for mode in (0o640,0o660,0o644):
            (self.secret/'n8n-encryption-key').chmod(mode)
            with self.subTest(mode=mode),self.assertRaisesRegex(h.SafetyError,'mode 0600'):
                h.need_secrets(self.c,'automation')

    def test_media_validation_does_not_modify_files(self):
        media=Path(self.c['MEDIA_ROOT']);media.mkdir()
        self.c['PUID']=str(os.getuid() or 1000);self.c['PGID']=str(os.getgid() or 1000)
        for rel in h.MEDIA_DIRS:(media/rel).mkdir(parents=True)
        a=media/'downloads/torrents/complete/movies/test.mkv';a.write_bytes(b'preserve me')
        b=media/'media/movies/test.mkv';os.link(a,b)
        def snapshot():return {str(p.relative_to(media)):(p.stat().st_ino,p.stat().st_nlink,p.stat().st_mtime_ns,p.stat().st_mode,p.read_bytes() if p.is_file() else None) for p in media.rglob('*')}
        before=snapshot()
        with patch.object(h,'mounted',return_value=media),contextlib.redirect_stdout(io.StringIO()):h.check_media(self.c)
        self.assertEqual(before,snapshot());self.assertEqual(a.stat().st_ino,b.stat().st_ino)

    def test_storage_requires_confirmation_before_writes(self):
        with patch.object(h,'mounted'),patch.object(h,'atomic') as write,patch.object(h,'root_only') as root:
            with self.assertRaises(h.SafetyError):h.configure_storage(self.c)
            write.assert_not_called();root.assert_not_called()

    def test_fstab_never_schedules_filesystem_repair(self):
        output=io.StringIO()
        with patch.object(h,'mounted'),contextlib.redirect_stdout(output):
            h.configure_storage(self.c,dry=True)
        lines=[line for line in output.getvalue().splitlines() if line.startswith('UUID=')]
        self.assertEqual(len(lines),2)
        self.assertTrue(all(line.split()[-2:]==['0','0'] for line in lines))
        existing='UUID='+self.c['MEDIA_UUID']+' '+self.c['MEDIA_ROOT']+' ext4 defaults 0 2\n'
        with patch.object(h,'mounted'),patch.object(h,'root_only'),patch.object(Path,'read_text',return_value=existing), \
             patch.object(h,'atomic') as write,contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(h.SafetyError,'automatic filesystem repair'):
                h.configure_storage(self.c,confirmed=True)
        write.assert_not_called()

    def test_restore_never_targets_media_or_existing_directory(self):
        with patch.object(h,'run') as run:
            for target in (self.c['MEDIA_ROOT']+'/restore',self.c['APPDATA_ROOT']):
                with self.assertRaises(h.SafetyError):h.restore(self.c,'abcdef',target)
            run.assert_not_called()

    def test_backend_credentials_cannot_bypass_backup_restore_destination_checks(self):
        (self.secret/'restic-password').write_text('temporary-password')
        extra=self.secret/'restic-env.json'
        for key,value in (('RESTIC_REPOSITORY',self.c['MEDIA_ROOT']+'/backup'),
                          ('RESTIC_PASSWORD_COMMAND','untrusted-command'),('PATH','/untrusted')):
            extra.write_text(json.dumps({key:value}))
            with self.subTest(key=key),patch.object(h,'root_only'),patch.object(h,'mounted'),patch.object(h,'run') as run:
                with self.assertRaisesRegex(h.SafetyError,'cannot override'):h.backup(self.c,init=True)
                with self.assertRaisesRegex(h.SafetyError,'cannot override'):
                    h.restore(self.c,'latest',self.c['RUNTIME_ROOT']+'/restore/new')
                run.assert_not_called()
        extra.write_text(json.dumps({'AWS_ACCESS_KEY_ID':'audit-id','AWS_SECRET_ACCESS_KEY':'audit-key'}))
        env=h.restic_environment(self.c)
        self.assertEqual(env['RESTIC_REPOSITORY'],self.c['RESTIC_REPOSITORY'])
        self.assertEqual(env['AWS_SECRET_ACCESS_KEY'],'audit-key')

    def test_optional_ai_excluded_from_defaults(self):
        self.assertNotIn('ai',h.CORE)
        with patch.object(h,'config',return_value=self.c),patch.object(h,'deploy') as deploy,patch.object(h,'gates'),patch.object(sys,'argv',['control','deploy-all','--dry-run']):
            h.main()
            self.assertNotIn('ai',[x.args[1] for x in deploy.call_args_list])

    def test_ai_memory_gate_allows_reserved_ram_but_rejects_smaller_hosts(self):
        dynamic=Path(self.c['RUNTIME_ROOT'])/'traefik/dynamic.yml'
        dynamic.parent.mkdir(parents=True)
        dynamic.write_text('{}\n')
        for total,allowed in ((0,False),(4096,False),(7679,False),
                              (7680,True),(7782,True),(8192,True)):
            with self.subTest(total_mib=total),patch.object(h,'need_secrets'), \
                 patch.object(h,'mounted') as mounted, \
                 patch.object(Path,'read_text',return_value=f'MemTotal: {total*1024} kB\nSwapTotal: 8388608 kB\n'):
                if allowed:
                    h.gates(self.c,'ai')
                else:
                    with self.assertRaisesRegex(h.SafetyError,'7680 MiB OS-visible RAM'):
                        h.gates(self.c,'ai')
                mounted.assert_called_once_with(self.c['DATA_ROOT'],self.c['DATA_UUID'])

    def test_private_services_cannot_enter_tunnel(self):
        for remote in ('terminal,docker','monitor','jellyfin','plex'):
            self.c.update(REMOTE_APPS=remote,REMOTE_READY='yes')
            with self.subTest(remote=remote),patch.object(h,'atomic') as write:
                with self.assertRaises(h.SafetyError):h.render(self.c)
                write.assert_not_called()

    def test_beszel_auth_keeps_native_token_and_private_callbacks(self):
        with patch.object(h,'atomic') as write,patch.object(h,'render_dockge_stacks'):
            h.render(self.c)
        dynamic=json.loads(next(call.args[1] for call in write.call_args_list
                               if call.args[0].name=='dynamic.yml'))['http']
        auth=dynamic['middlewares']['beszel-sso']['forwardAuth']
        self.assertEqual(auth['authRequestHeaders'],['Cookie'])
        self.assertFalse(auth['trustForwardHeader'])
        self.assertNotIn('authResponseHeaders',auth)
        callback=dynamic['routers']['beszel-outpost']
        self.assertEqual(callback['entryPoints'],['websecure'])
        self.assertEqual(callback['middlewares'],['private@file','headers@file'])
        self.assertEqual(callback['rule'],'Host(`monitor.lab.test`) && PathPrefix(`/outpost.goauthentik.io/`)')
        self.assertGreater(callback['priority'],dynamic['routers']['outpost']['priority'])

    def test_firewall_rejects_world_admin_cidrs_before_any_command(self):
        import runpy
        c={**self.c,'LAN_INTERFACE':'eth0'}
        for cidr in ('0.0.0.0/0','::/0'):
            with self.subTest(cidr=cidr),patch.object(h,'config',return_value={**c,'ADMIN_CIDRS':cidr}), \
                 patch.object(h,'run') as run,patch.object(sys,'argv',['firewall','--apply']):
                with self.assertRaisesRegex(h.SafetyError,'default route'):
                    runpy.run_path(str(h.ROOT/'scripts/lib/firewall.py'))
            run.assert_not_called()

    def test_firewall_admin_split_dns_is_limited_to_configured_sources(self):
        import ipaddress
        import runpy
        c={**self.c,'LAN_INTERFACE':'eth0','LAN_CIDR':'10.2.3.0/24',
           'ADMIN_CIDRS':'10.2.3.0/24,100.103.106.42/32'}
        with patch.object(h,'config',return_value=c),patch.object(h,'run') as run, \
             patch.object(sys,'argv',['firewall','--dry-run']),contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(h.ROOT/'scripts/lib/firewall.py'))
        commands=[call.args[0] for call in run.call_args_list]
        rules=[cmd[4:] for cmd in commands if cmd[:4]==['iptables','-w','-A','HL-DOCKER']]

        def verdict(source, protocol, port):
            for rule in rules:
                if '-s' in rule and ipaddress.ip_address(source) not in ipaddress.ip_network(rule[rule.index('-s')+1]):
                    continue
                if '-p' in rule and rule[rule.index('-p')+1]!=protocol:
                    continue
                option=next((x for x in ('--dport','--dports') if x in rule),None)
                if option and str(port) not in rule[rule.index(option)+1].split(','):
                    continue
                return rule[rule.index('-j')+1]
            self.fail('Published-port rules must have a terminal verdict')

        for protocol in ('tcp','udp'):
            for source,expected in [('10.2.3.20','RETURN'),('100.103.106.42','RETURN'),
                                    ('100.103.106.43','DROP'),('198.51.100.20','DROP')]:
                with self.subTest(protocol=protocol,source=source):
                    self.assertEqual(verdict(source,protocol,53),expected)
        for protocol,port in [('tcp',443)]:
            self.assertEqual(verdict('100.103.106.42',protocol,port),'RETURN')
        for protocol,port in [('tcp',8096),('tcp',32400),('udp',443),('tcp',5432),('tcp',2375),('udp',6881)]:
            self.assertEqual(verdict('100.103.106.42',protocol,port),'DROP')
        self.assertEqual(verdict('10.2.3.20','tcp',8096),'RETURN')
        self.assertEqual(verdict('198.51.100.20','tcp',8096),'DROP')
        self.assertEqual(verdict('10.2.3.20','tcp',32400),'DROP')
        jump=next(cmd for cmd in commands if cmd[:4]==['iptables','-w','-I','DOCKER-USER'])
        self.assertEqual(jump[jump.index('--ctorigdst')+1],c['LAN_IP'])
        self.assertEqual(jump[jump.index('--ctstate')+1],'NEW')

    def test_mount_guard_stops_on_failure(self):
        with patch.object(h,'check_media',side_effect=h.SafetyError('missing')),patch.object(h,'mounted'),patch.object(h,'compose') as compose:
            with self.assertRaises(h.SafetyError):h.guard(self.c)
            self.assertEqual([call.args[1] for call in compose.call_args_list], ['media','storage'])

    def test_guard_attempts_every_affected_stack_after_one_stop_fails(self):
        def stop(c, stack, *args, **kwargs):
            if stack == 'media': raise subprocess.CalledProcessError(1, ['docker', 'compose', 'stop'])
        with patch.object(h,'check_media',side_effect=h.SafetyError('missing')), \
             patch.object(h,'mounted',side_effect=h.SafetyError('missing')), \
             patch.object(h,'compose',side_effect=stop) as compose:
            with self.assertRaisesRegex(h.SafetyError, 'stop FAILED for: media'):
                h.guard(self.c)
        self.assertEqual([call.args[1] for call in compose.call_args_list], ['media','storage','management','ai'])

    def test_health_rejects_empty_partial_and_starting_stacks(self):
        for rows in ([], [{'Service':'postgres','State':'running','Health':'healthy'}],
                     [{'Service':'postgres','State':'running','Health':'healthy'},
                      {'Service':'server','State':'running','Health':'starting'}]):
            def compose(c, stack, *args, **kwargs):
                return 'postgres\nserver\n' if args[0]=='config' else json.dumps(rows)
            with self.subTest(rows=rows), patch.object(h,'compose',side_effect=compose):
                with self.assertRaises(h.SafetyError): h.health(self.c,'identity')
        with patch.object(h,'compose',return_value=''):
            with self.assertRaises(h.SafetyError): h.health(self.c,'identity')
            with self.assertRaises(h.SafetyError): h.health(self.c)

    def test_health_accepts_completed_guard_and_healthy_consumers(self):
        rows=[{'Service':'data-guard','State':'exited','ExitCode':0},
              {'Service':'files','State':'running','Health':'healthy'}]
        def compose(c, stack, *args, **kwargs):
            return 'data-guard\nfiles\n' if args[0]=='config' else json.dumps(rows)
        with patch.object(h,'compose',side_effect=compose), contextlib.redirect_stdout(io.StringIO()):
            h.health(self.c,'storage')

    def test_backup_restart_guard_blocks_media_if_disk_removed(self):
        # A failure after application stop must still attempt restart of other applications.
        (Path(self.c['SECRETS_ROOT'])/'restic-password').write_text('test-only-password')
        (Path(self.c['RUNTIME_ROOT'])/'dumps').mkdir(parents=True)
        calls=[]
        def compose(c,n,*args,**kwargs):
            calls.append((n,args))
            if args[0]=='ps':return 'radarr\n' if n=='media' else ('kuma\n' if n=='monitoring' else '')
            return ''
        with patch.object(h,'mounted'),patch.object(h,'compose',side_effect=compose),patch.object(h,'check_media',side_effect=h.SafetyError('unplugged')),contextlib.redirect_stderr(io.StringIO()),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(h.SafetyError):h.backup(self.c,dry=True)
        self.assertFalse(any(n=='media' and args[0]=='start' for n,args in calls))
        self.assertIn(('monitoring',('start','--wait','--wait-timeout','600','kuma')),calls)
        calls.clear(); self.c['FILES_MEDIA_READONLY'] = 'yes'
        def files_compose(c, n, *args, **kwargs):
            calls.append((n, args))
            return 'files\n' if n == 'storage' and args[0] == 'ps' else ''
        with patch.object(h, 'mounted'), patch.object(h, 'compose', side_effect=files_compose), \
             patch.object(h, 'check_media', side_effect=h.SafetyError('unplugged')), \
             contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(h.SafetyError): h.backup(self.c, dry=True)
        self.assertFalse(any(n == 'storage' and args[0] == 'start' for n, args in calls))

    def test_rendered_routes_preserve_access_boundaries(self):
        runtime=Path(self.c['RUNTIME_ROOT'])
        for sub in ('traefik','homepage'):(runtime/sub).mkdir(parents=True)
        self.c.update(REMOTE_APPS='auth,home,files,hooks,bazarr',COMPOSE_PROFILES='bazarr',REMOTE_READY='yes',ADMIN_CIDRS='10.2.3.0/24')
        h.render(self.c)
        dynamic=json.loads((runtime/'traefik/dynamic.yml').read_text())
        routers=dynamic['http']['routers']
        self.assertIn('PathPrefix(`/webhook/`)',routers['remote-hooks']['rule'])
        self.assertNotIn('/webhook-test',routers['remote-hooks']['rule'])
        for name,router in routers.items():
            self.assertNotIn('terminal',router['rule'])
            self.assertNotIn('docker.',router['rule'])
        self.assertEqual(routers['remote-files']['middlewares'],['headers@file'])
        self.assertIn('sso@file',routers['remote-home']['middlewares'])
        self.assertNotIn('hooks.',routers['remote-outpost']['rule'])
        self.assertNotIn('files.',routers['remote-outpost']['rule'])
        self.assertIn('sso@file', routers['remote-bazarr']['middlewares'])
        self.assertIn('bazarr.', routers['remote-outpost']['rule'])
        self.assertIn('home.',routers['remote-outpost']['rule'])
        ingress=json.loads((runtime/'cloudflared.yml').read_text())['ingress']
        self.assertEqual(ingress[-1],{'service':'http_status:404'})
        self.assertTrue(all('noTLSVerify' not in i.get('originRequest',{}) for i in ingress))
        self.assertEqual((runtime/'files.yaml').stat().st_mode & 0o777,0o600)
        self.assertTrue(all(not source['config']['defaultEnabled'] for source in
                            json.loads((runtime/'files.yaml').read_text())['server']['sources']))

    def test_files_optional_media_sources_are_guarded_and_not_default_grants(self):
        runtime = Path(self.c['RUNTIME_ROOT'])
        for sub in ('traefik', 'homepage'): (runtime / sub).mkdir(parents=True)
        self.c['FILES_MEDIA_READONLY'] = 'yes'
        h.render(self.c)
        sources = json.loads((runtime / 'files.yaml').read_text())['server']['sources']
        self.assertEqual({x['name'] for x in sources}, {'Personal', 'Shared', 'Media', 'Downloads'})
        self.assertTrue(all(x['config']['defaultEnabled'] is False for x in sources))
        with patch.object(h, 'run') as run:
            h.compose(self.c, 'storage', 'config', '--quiet')
        self.assertIn(h.ROOT / 'stacks/storage/media-readonly.yaml', run.call_args.args[0])
        with patch.object(h, 'need_secrets'), patch.object(h, 'check_media', side_effect=h.SafetyError('wrong UUID')):
            with self.assertRaisesRegex(h.SafetyError, 'wrong UUID'): h.gates(self.c, 'storage')
        self.c['FILES_MEDIA_READONLY'] = 'no'
        h.render(self.c)
        sources = json.loads((runtime / 'files.yaml').read_text())['server']['sources']
        self.assertEqual({x['name'] for x in sources}, {'Personal', 'Shared'})

    def test_filebrowser_temporary_password_is_removed_from_render_on_staged_cleanup(self):
        import files_setup
        runtime = Path(self.c['RUNTIME_ROOT'])
        for sub in ('traefik', 'homepage'): (runtime / sub).mkdir(parents=True)
        (Path(self.c['APPDATA_ROOT']) / 'files').mkdir(parents=True)
        files_setup.prepare_bootstrap(self.c, 'owner', 'private-bootstrap-password')
        h.render(self.c)
        self.assertIn('private-bootstrap-password', (runtime / 'files.yaml').read_text())
        self.assertEqual((runtime / 'files.yaml').stat().st_mode & 0o777, 0o600)
        pending = files_setup.bootstrap_path(self.c)
        pending.rename(pending.with_suffix('.verified'))
        h.render(self.c)
        self.assertNotIn('private-bootstrap-password', (runtime / 'files.yaml').read_text())
        self.assertEqual(files_setup.bootstrap_credentials(self.c)['username'], 'owner')

    def test_backup_failure_restarts_original_running_services(self):
        (self.secret/'restic-password').write_text('test-only-password')
        (Path(self.c['RUNTIME_ROOT'])/'dumps').mkdir(parents=True)
        calls=[]
        def compose(c,n,*args,**kwargs):
            calls.append((n,args))
            if args[0]=='ps':return 'kuma\n' if n=='monitoring' else ''
            return ''
        def run(cmd,**kwargs):
            if cmd[:2]==['restic','backup']:raise subprocess.CalledProcessError(1,cmd)
            return ''
        with patch.object(h,'root_only'),patch.object(h,'mounted'),patch.object(h,'compose',side_effect=compose),patch.object(h,'run',side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):h.backup(self.c)
        self.assertIn(('monitoring',('stop','kuma')),calls)
        self.assertIn(('monitoring',('start','--wait','--wait-timeout','600','kuma')),calls)
        calls.clear(); self.c['FILES_MEDIA_READONLY'] = 'yes'
        def files_compose(c, n, *args, **kwargs):
            calls.append((n, args))
            return 'files\n' if n == 'storage' and args[0] == 'ps' else ''
        with patch.object(h, 'mounted'), patch.object(h, 'compose', side_effect=files_compose), \
             patch.object(h, 'check_media', side_effect=h.SafetyError('unplugged')), \
             contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(h.SafetyError): h.backup(self.c, dry=True)
        self.assertFalse(any(n == 'storage' and args[0] == 'start' for n, args in calls))
        self.assertFalse((Path(self.c['RUNTIME_ROOT'])/'backup-status.json').exists())

    def test_backup_restart_failure_does_not_publish_success(self):
        (self.secret/'restic-password').write_text('test-only-password')
        runtime=Path(self.c['RUNTIME_ROOT']); (runtime/'dumps').mkdir(parents=True)
        def compose(c,n,*args,**kwargs):
            if args[0]=='ps': return 'kuma\n' if n=='monitoring' else ''
            if args[0]=='start': raise subprocess.CalledProcessError(1,['docker','compose','start'])
            return ''
        with patch.object(h,'root_only'), patch.object(h,'mounted'), \
             patch.object(h,'compose',side_effect=compose), patch.object(h,'run'), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(h.SafetyError,'not restarted'): h.backup(self.c)
        self.assertFalse((runtime/'backup-status.json').exists())

    def test_mount_guard_rejects_non_block_expected_device(self):
        import mount_guard
        device=self.base/'not-a-device';device.write_text('not a block device')
        with self.assertRaises(RuntimeError):mount_guard.check(str(self.base),str(device))

    def test_mount_guard_rejects_symlinked_parent_inside_same_filesystem(self):
        import mount_guard
        import stat
        from types import SimpleNamespace
        root=self.base/'media'; root.mkdir()
        actual=self.base/'redirected'; actual.mkdir()
        (actual/'movies').mkdir(); (root/'media').symlink_to(actual)
        original=os.stat
        device=str(self.base/'expected-device')
        def inspect(path,*args,**kwargs):
            if str(path)==device:
                return SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=root.stat().st_dev)
            return original(path,*args,**kwargs)
        with patch.object(mount_guard.os,'stat',side_effect=inspect),patch.dict(os.environ,{'GUARD_KIND':'media'}):
            with self.assertRaisesRegex(RuntimeError,'redirected'):mount_guard.check(str(root),device)

    def test_existing_secret_is_not_rotated(self):
        key=self.secret/'n8n-encryption-key';key.write_text('keep-existing-key')
        # Generation is root-gated; mock privilege and avoid root ownership writes on this Mac.
        with patch.object(h,'root_only'),patch.object(h.os,'chown'),patch.object(h.os,'geteuid',return_value=0):
            h.generate_secrets(self.c)
        self.assertEqual(key.read_text(),'keep-existing-key')


    def test_postgres_dump_preserves_restic_backend_environment(self):
        (self.secret/'restic-password').write_text('test-only-password')
        (Path(self.c['RUNTIME_ROOT'])/'dumps').mkdir(parents=True)
        seen=[]
        def compose(c,n,*args,**kwargs):
            if args[0]=='ps':return 'postgres\nserver\n' if n=='identity' else ''
            return ''
        def run(cmd,**kwargs):
            if cmd[:2]==['restic','backup']:seen.append(kwargs['env'])
            return ''
        def pg_run(cmd,**kwargs):
            self.assertIn('pg_dump',cmd)
            kwargs['stdout'].write('-- consistent test dump\n')
        with patch.object(h,'root_only'),patch.object(h,'mounted'),patch.object(h,'compose',side_effect=compose),patch.object(h,'run',side_effect=run),patch.object(h.subprocess,'run',side_effect=pg_run):
            h.backup(self.c)
        self.assertEqual(seen[0]['RESTIC_REPOSITORY'],self.c['RESTIC_REPOSITORY'])
        self.assertEqual(seen[0]['RESTIC_PASSWORD_FILE'],str(self.secret/'restic-password'))
        manifest=json.loads((Path(self.c['RUNTIME_ROOT'])/'dumps/manifest.json').read_text())
        self.assertEqual(manifest['fresh_logical_dumps'],['authentik'])


if __name__=='__main__':unittest.main()
