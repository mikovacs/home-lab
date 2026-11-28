"""Review and pin one existing Traefik address; never trust a shared subnet."""
import ipaddress
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import homelab as h


def address(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        raise h.SafetyError('TRAEFIK_PROXY_IP must be one IPv4 address') from None
    h.require(ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast),
              'Traefik proxy address must be a private Docker IPv4 address')
    return ip


def require_persistent_trust(c):
    """Restored OIDC appdata must never restart with an unpinned proxy."""
    config = Path(c['APPDATA_ROOT']) / 'radarr/config.xml'
    h.require(not config.is_symlink(), 'Radarr configuration cannot be a symlink')
    if not config.exists():
        return  # Fresh native bootstrap has not enabled OIDC yet.
    try:
        root = ET.fromstring(config.read_text())
    except (OSError, ET.ParseError):
        raise h.SafetyError('Cannot inspect Radarr authentication before proxy startup') from None
    if root.findtext('AuthenticationMethod', '').strip().lower() == 'oidc':
        h.require(c.get('TRAEFIK_PROXY_IP'),
                  'Restored/existing Radarr OIDC requires TRAEFIK_PROXY_IP in the external host.env; '
                  'recover the reviewed proxy address before recreating infrastructure or media')
        address(c['TRAEFIK_PROXY_IP'])


def inspect_proxy(c):
    ids = h.compose(c, 'infrastructure', 'ps', '-q', 'traefik', capture=True).split()
    h.require(len(ids) == 1, 'Start exactly one managed Traefik container before reviewing proxy trust')
    container = json.loads(h.run(['docker', 'inspect', ids[0]], capture=True))[0]
    labels = container.get('Config', {}).get('Labels', {})
    h.require(labels.get('com.docker.compose.project') == 'homelab-infrastructure'
              and labels.get('com.docker.compose.service') == 'traefik', 'Unexpected proxy container identity')
    connection = container['NetworkSettings']['Networks'].get(c['PROXY_NETWORK'], {})
    ip = address(connection.get('IPAddress', ''))
    network = json.loads(h.run(['docker', 'network', 'inspect', c['PROXY_NETWORK']], capture=True))[0]
    h.require(network.get('Driver') == 'bridge' and not network.get('EnableIPv6'),
              'Review non-bridge or dual-stack proxy networking separately')
    pools = [ipaddress.ip_network(x['Subnet']) for x in network.get('IPAM', {}).get('Config', []) if x.get('Subnet')]
    h.require(any(ip in pool for pool in pools if pool.version == 4), 'Proxy address is outside the network IPAM pools')
    for cid, peer in network.get('Containers', {}).items():
        h.require(peer.get('IPv4Address', '').split('/')[0] != str(ip) or cid == container['Id'],
                  'Proxy address is assigned to a different container')
    h.require(not c.get('TRAEFIK_PROXY_IP') or c['TRAEFIK_PROXY_IP'] == str(ip),
              'Recorded proxy address differs from the running proxy; review the incomplete migration')
    return str(ip)


def inspect(c):
    ip = address(inspect_proxy(c))
    config = Path(c['APPDATA_ROOT']) / 'radarr/config.xml'
    h.require(config.is_file() and not config.is_symlink(), 'Initialize Radarr locally before adopting proxy trust')
    root = ET.fromstring(config.read_text())
    radarr_ids = h.compose(c, 'media', 'ps', '-q', 'radarr', capture=True).split()
    h.require(len(radarr_ids) == 1, 'Start exactly one managed Radarr container before reviewing effective trust')
    radarr = json.loads(h.run(['docker', 'inspect', radarr_ids[0]], capture=True))[0]
    labels = radarr.get('Config', {}).get('Labels', {})
    h.require(labels.get('com.docker.compose.project') == 'homelab-media'
              and labels.get('com.docker.compose.service') == 'radarr', 'Unexpected Radarr container identity')
    allowed = {'RADARR__SERVER__TRUSTEDNETWORKS', 'RADARR__AUTH__OIDCCLIENTID', 'RADARR__AUTH__OIDCAUTHORITY'}
    environment = {}
    for item in radarr.get('Config', {}).get('Env', []):
        key, _, value = item.partition('=')
        if key.upper() in allowed: environment[key.upper()] = value
    xml_trust = root.findtext('TrustedNetworks', '').strip()
    trust = environment.get('RADARR__SERVER__TRUSTEDNETWORKS', xml_trust).strip()
    h.require(trust in ('', str(ip), str(ip) + '/32'),
              'Effective Radarr TrustedNetworks conflicts with single-proxy trust; review it without overwriting')
    # Deliberately do not return client secrets, API keys, cookies or complete XML.
    return {'address': str(ip), 'trusted': trust or '(empty)',
            'client_id': environment.get('RADARR__AUTH__OIDCCLIENTID', root.findtext('OidcClientId', '')),
            'authority': environment.get('RADARR__AUTH__OIDCAUTHORITY', root.findtext('OidcAuthority', ''))}
