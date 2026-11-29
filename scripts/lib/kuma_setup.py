"""Version-bound Kuma Socket.IO adapter, using its bundled client inside the container."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
import subprocess

import homelab as h

# Credentials and event payloads enter through stdin, never Node arguments or files.
# This is Kuma's native UI protocol, not a claimed public REST API.
CLIENT = r'''
const fs = require('fs');
let socket;
const fail = () => { if (socket) socket.close(); process.stdout.write(JSON.stringify({ok:false})); process.exit(1); };
const timer = setTimeout(fail, 45000);
(async () => {
  if (require('/app/package.json').version !== '2.5.12') throw new Error();
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  const {io} = require('/app/node_modules/socket.io-client');
  socket = io('http://127.0.0.1:3001', {transports:['websocket'], reconnection:false, timeout:10000});
  let monitors, notifications, needsSetup = false;
  socket.on('setup', () => { needsSetup = true; });
  socket.on('monitorList', value => {monitors=value;});
  socket.on('notificationList', value => {notifications=value;});
  await new Promise((resolve,reject) => {socket.once('connect',resolve); socket.once('connect_error',reject);});
  const call = (name,args) => new Promise((resolve,reject) => {
    socket.timeout(30000).emit(name,...args,(error,result) => {
      if (error || !result || result.ok !== true) reject(new Error()); else resolve(result);
    });
  });
  let auth;
  try { auth = input.jwt ? await call('loginByToken',[input.jwt]) : await call('login',[input.login]); }
  catch (error) {
    if (!input.bootstrap || input.event !== 'snapshot' || !needsSetup) throw error;
    await call('setup',[input.login.username,input.login.password]);
    auth = await call('login',[input.login]);
  }
  const allowed = ['snapshot','add','getMonitor','editMonitor','addNotification','testNotification'];
  if (!allowed.includes(input.event)) throw new Error();
  const result = input.event === 'snapshot' ? {monitors,notifications} : await call(input.event,input.args);
  if (input.event === 'snapshot' && (!monitors || !notifications)) throw new Error();
  socket.close(); clearTimeout(timer);
  process.stdout.write(JSON.stringify({ok:true,token:auth.token || input.jwt,result}));
})().catch(fail);
'''


class API:
    def __init__(self, c, username, password, otp='', *, bootstrap=False):
        self.c = c
        self.login = {'username': username, 'password': password, 'token': otp or None}
        self.jwt = None
        self.bootstrap = bootstrap

    def call(self, event, *args):
        request = {'event': event, 'args': args, 'jwt': self.jwt, 'bootstrap': self.bootstrap}
        if not self.jwt: request['login'] = self.login
        try:
            response = h.compose(self.c, 'monitoring', 'exec', '-T', 'kuma', 'node', '-e', CLIENT,
                                 capture=True, stdin_text=json.dumps(request))
            data = json.loads(response)
            h.require(data.get('ok') and data.get('token'), 'Kuma native session failed')
        except (subprocess.CalledProcessError, ValueError):
            raise h.SafetyError('Kuma native request failed; check pinned version, native credentials/MFA and readiness') from None
        self.jwt = data['token']; self.login = None; self.bootstrap = False
        return data['result']

    def snapshot(self):
        data = self.call('snapshot')
        h.require(isinstance(data.get('monitors'), dict) and isinstance(data.get('notifications'), list), 'Unsupported Kuma inventory')
        return data


PORTS = {'radarr': 7878, 'sonarr': 8989, 'prowlarr': 9696, 'qbittorrent': 8080, 'bazarr': 6767,
         'jellyfin': 8096, 'webui': 8080, 'n8n': 5678, 'beszel': 8090}


def monitor(name):
    h.require(name in PORTS, 'Unsupported internal monitor')
    return {'name': 'HomeLab ' + name + ' TCP', 'type': 'port', 'hostname': name, 'port': PORTS[name],
            'interval': 60, 'retryInterval': 60, 'maxretries': 2, 'resendInterval': 0,
            'active': True, 'upsideDown': False, 'notificationIDList': {}, 'accepted_statuscodes': ['200-299'],
            'maxredirects': 0, 'timeout': 10, 'parent': None, 'conditions': [],
            'kafkaProducerBrokers': [], 'kafkaProducerSaslOptions': {}, 'rabbitmqNodes': []}


@dataclass
class Plan:
    inventory: dict = field(repr=False)
    missing: list
    ids: list


def plan(api, names):
    h.require(names and len(names) == len(set(names)), 'Select distinct monitor names')
    inventory = api.snapshot(); missing = []; ids = []
    for name in names:
        desired = monitor(name)
        candidates = [x for x in inventory['monitors'].values() if x.get('name') == desired['name']
                      or x.get('type') == 'port' and x.get('hostname') == name and x.get('port') == PORTS[name]]
        h.require(len(candidates) <= 1, 'Duplicate monitor for ' + name)
        if candidates:
            existing = candidates[0]
            h.require(all(existing.get(k) == desired[k] for k in ('type', 'hostname', 'port', 'interval', 'maxretries', 'upsideDown'))
                      and existing.get('active'), 'Existing monitor conflicts: ' + name)
            ids.append(existing['id'])
        else: missing.append(desired)
    return Plan(inventory, missing, ids)


def apply(api, names, reviewed):
    h.require(plan(api, names) == reviewed, 'Kuma inventory changed after review')
    for item in reviewed.missing: api.call('add', item)
    after = plan(api, names)
    h.require(not after.missing, 'Monitor creation did not persist')
    return after.ids


def resend(sender, recipient, key):
    for address in (sender, recipient):
        h.require(re.fullmatch(r'[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+', address), 'Use a single sender and recipient email address')
    h.require(key.startswith('re_') and not any(x.isspace() for x in key), 'Enter the Resend API key through hidden input')
    return {'name': 'HomeLab Resend', 'type': 'Resend', 'resendApiKey': key, 'resendFromEmail': sender,
            'resendToEmail': recipient, 'resendFromName': 'HomeLab', 'isDefault': False, 'applyExisting': False}


def icloud(sender, recipient, username, password):
    from mail_setup import settings, address
    settings(username, sender, password); address(recipient)
    return {'name': 'HomeLab iCloud', 'type': 'smtp', 'smtpHost': 'smtp.mail.me.com',
            'smtpPort': 587, 'smtpSecure': False, 'smtpIgnoreTLSError': False,
            'smtpUsername': username, 'smtpPassword': password, 'smtpFrom': sender,
            'smtpTo': recipient, 'isDefault': False, 'applyExisting': False}


def notification_plan(api, desired, ids):
    inventory = api.snapshot()
    h.require(ids and set(ids) <= {x['id'] for x in inventory['monitors'].values()}, 'Select existing monitors only')
    # Kuma list and detail serializers have different derived path metadata.
    # Compare like-for-like detailed objects before an update, preserving every field.
    inventory['selected'] = {str(i): api.call('getMonitor', i)['monitor'] for i in ids}
    rows = [x for x in inventory['notifications'] if x.get('name') == desired['name']]
    h.require(len(rows) <= 1, 'Duplicate managed notification')
    existing = rows[0] if rows else None
    if existing:
        config = json.loads(existing['config'])
        h.require(all(config.get(k) == v for k, v in desired.items()), 'Existing notification conflicts; no credential rotation')
    return inventory, existing


def notification_apply(api, desired, ids, reviewed):
    h.require(notification_plan(api, desired, ids) == reviewed, 'Notification/monitor inventory changed after review')
    # This sends a real email when explicitly invoked. Tests use a mocked native API.
    api.call('testNotification', desired)
    existing = reviewed[1]
    notification_id = existing['id'] if existing else api.call('addNotification', desired, None)['id']
    for monitor_id in ids:
        current = api.call('getMonitor', monitor_id)['monitor']
        original = reviewed[0]['selected'][str(monitor_id)]
        h.require(current == original, 'Monitor changed before notification assignment; rebuild review')
        updated = deepcopy(current)
        updated.setdefault('notificationIDList', {})[str(notification_id)] = True
        if updated != current: api.call('editMonitor', updated)
        observed = api.call('getMonitor', monitor_id)['monitor']
        h.require(observed.get('notificationIDList', {}).get(str(notification_id)) is True,
                  'Selected monitor notification assignment did not persist')
    after, saved = notification_plan(api, desired, ids)
    h.require(saved and saved['id'] == notification_id, 'Notification readback failed')
    return notification_id


def health_catalog(c, stacks):
    """Fixed local endpoints only; no credentials, browser redirects or arbitrary URLs."""
    import ipaddress
    h.require(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', c['DOMAIN']), 'Invalid service domain')
    address = ipaddress.IPv4Address(c['LAN_IP'])
    h.require(address.is_private and not address.is_loopback, 'DNS check requires the configured private LAN server')
    endpoints = {'family-health': ('http://family:3000/api/health', 'family'),
                 'auth-ready': ('http://server:9000/-/health/ready/', None),
                 'auth-tls': ('https://auth.' + c['DOMAIN'] + '/-/health/ready/', None),
                 'jellyfin-health': ('http://jellyfin:8096/health', 'media'),
                 'files-health': ('http://files:8080/health', 'storage'),
                 'n8n-ready': ('http://n8n:5678/healthz/readiness', 'automation')}
    result = {}
    for name, (url, stack) in endpoints.items():
        if stack and stack not in stacks: continue
        item = monitor('jellyfin')
        item.update(name='HomeLab ' + name, type='http', url=url, method='GET',
                    ignoreTls=False, expiryNotification=url.startswith('https:'), accepted_statuscodes=['200'],
                    maxredirects=0, authMethod=None)
        result[name] = item
    dns = monitor('jellyfin')
    dns.update(name='HomeLab local DNS', type='dns', hostname='auth.' + c['DOMAIN'], port=53,
               dns_resolve_type='A', dns_resolve_server=str(address))
    result['local-dns'] = dns
    return result


def health_plan(api, catalog, names):
    h.require(names and len(names) == len(set(names)) and set(names) <= set(catalog), 'Select listed health checks only')
    inventory = api.snapshot(); missing = []; ids = []
    for name in names:
        desired = catalog[name]
        candidates = [row for row in inventory['monitors'].values() if row.get('name') == desired['name']
                      or row.get('type') == desired['type'] and
                      (row.get('url') == desired.get('url') if desired['type'] == 'http' else
                       row.get('hostname') == desired['hostname'] and row.get('dns_resolve_server') == desired['dns_resolve_server'])]
        h.require(len(candidates) <= 1, 'Ambiguous health monitor: ' + name)
        if candidates:
            row = candidates[0]
            keys = ['type', 'interval', 'maxretries', 'active', 'upsideDown']
            keys += (['url', 'method', 'ignoreTls', 'expiryNotification', 'accepted_statuscodes', 'maxredirects']
                     if desired['type'] == 'http' else ['hostname', 'dns_resolve_type', 'dns_resolve_server'])
            h.require(all(row.get(key) == desired[key] for key in keys), 'Conflicting health monitor: ' + name)
            h.require(not row.get('proxyId') and not row.get('authMethod') and not row.get('headers'),
                      'Existing monitor uses custom authentication/proxy/headers; review separately')
            ids.append(row['id'])
        else: missing.append(desired)
    return Plan(inventory, missing, ids)


def health_apply(api, catalog, names, reviewed):
    h.require(health_plan(api, catalog, names) == reviewed, 'Health monitor inventory changed after review')
    for item in reviewed.missing: api.call('add', item)
    after = health_plan(api, catalog, names)
    h.require(not after.missing, 'Health checks did not persist')
    return after.ids
