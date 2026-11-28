"""Bounded host-side subnet-route setup; enrollment and tailnet grants stay manual."""
from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path

import homelab as h

MARKER = '# Managed by HomeLab Tailscale forwarding\n'
FORWARDING = MARKER + 'net.ipv4.ip_forward = 1\n'


@dataclass
class Plan:
    route: str
    before: dict
    admins: str
    sysctl_before: str | None


def inspect():
    status = json.loads(h.run(['tailscale', 'status', '--json'], capture=True))
    h.require(status.get('BackendState') == 'Running' and status.get('Self', {}).get('Online'),
              'Install/enroll Tailscale and bring the server online first')
    prefs = json.loads(h.run(['tailscale', 'debug', 'prefs'], capture=True))
    h.require(all(key in prefs for key in ('AdvertiseRoutes', 'NoSNAT', 'CorpDNS')), 'Unsupported Tailscale preferences schema')
    return {key: prefs[key] for key in ('AdvertiseRoutes', 'NoSNAT', 'CorpDNS')}


def plan(c, devices, sysctl=Path('/etc/sysctl.d/90-homelab-tailscale.conf')):
    address = ipaddress.IPv4Address(c['LAN_IP'])
    h.require(address.is_private and not address.is_loopback and not address.is_link_local, 'Expected private server LAN IPv4')
    lan = ipaddress.IPv4Network(c['LAN_CIDR'], strict=True)
    h.require(address in lan, 'Server address is outside configured LAN')
    route = str(address) + '/32'
    tailnet = ipaddress.IPv4Network('100.64.0.0/10')
    admins = []
    for device in devices:
        network = ipaddress.IPv4Network(device, strict=True)
        h.require(network.prefixlen == 32 and network.subnet_of(tailnet), 'Choose explicit administrator Tailscale /32 devices')
        admins.append(str(network))
    h.require(admins and len(admins) == len(set(admins)), 'Select distinct administrator devices')
    before = inspect()
    h.require(before['AdvertiseRoutes'] in (None, [], [route]),
              'Existing advertised routes conflict; no route replacement or exit-node withdrawal is automated')
    h.require(not sysctl.is_symlink(), 'Forwarding configuration cannot be symlinked')
    original = sysctl.read_text() if sysctl.exists() else None
    h.require(original is None or original == FORWARDING, 'Existing forwarding file conflicts')
    return Plan(route, before, ','.join([str(lan)] + sorted(admins)), original)


def apply(c, devices, reviewed, sysctl=Path('/etc/sysctl.d/90-homelab-tailscale.conf')):
    h.root_only()
    h.require(plan(c, devices, sysctl) == reviewed, 'Tailscale state changed after review')
    if reviewed.sysctl_before is None: h.atomic(sysctl, FORWARDING, 0o644)
    h.run(['sysctl', '-w', 'net.ipv4.ip_forward=1'])
    desired = {'AdvertiseRoutes': [reviewed.route], 'NoSNAT': True, 'CorpDNS': False}
    if reviewed.before != desired:
        h.run(['tailscale', 'set', '--advertise-routes=' + reviewed.route,
               '--snat-subnet-routes=false', '--accept-dns=false'])
    h.require(inspect() == desired, 'Tailscale host settings did not persist; keep remote acceptance pending')
    return reviewed.admins
