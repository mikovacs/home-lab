"""Native OIDC activation preserves authentication and rejects conflicting identities."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import radarr_oidc as r


class API:
    def __init__(self):
        self.config = {'id': 1, 'authenticationMethod': 'forms', 'authenticationRequired': 'enabled',
                       'oidcAuthority': '', 'oidcClientId': '', 'oidcClientSecret': '',
                       'oidcUserIdentifier': '', 'oidcScopes': 'openid profile email',
                       'trustedNetworks': '172.20.0.2/32', 'password': 'existing-private-hash', 'unrelated': 'keep'}
        self.writes = []; self.interrupt = False
    def request(self, method, path, data=None):
        if method == 'GET': return deepcopy(self.config)
        assert (method, path) == ('PUT', '/config/host/1')
        self.writes.append(deepcopy(data)); self.config = deepcopy(data); self.config['oidcClientSecret'] = '********'
        if self.interrupt: raise ConnectionError('Lost acknowledgement')
        return deepcopy(self.config)


class RadarrOIDCTests(unittest.TestCase):
    def test_activation_resume_uses_masked_secret_and_preserves_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, 'discovery'):
            c = {'DOMAIN': 'lab.test', 'TRAEFIK_PROXY_IP': '172.20.0.2', 'SECRETS_ROOT': str(Path(tmp).resolve())}
            client = {'clientId': 'native-client', 'clientSecret': 'private-client-secret'}
            api = API(); api.interrupt = True
            reviewed = r.plan(api, c, client, 'owner@lab.test')
            self.assertNotIn('private', repr(reviewed))
            with self.assertRaises(ConnectionError): r.apply(api, c, client, 'owner@lab.test', reviewed)
            api.interrupt = False
            r.apply(api, c, client, 'owner@lab.test', r.plan(api, c, client, 'owner@lab.test'))
            self.assertEqual(len(api.writes), 1)
            self.assertEqual(api.config['authenticationRequired'], 'enabled')
            self.assertEqual(api.config['password'], 'existing-private-hash')
            self.assertEqual(api.config['unrelated'], 'keep')
            snapshot = Path(tmp) / 'radarr-before-native-oidc.json'
            self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(snapshot.read_text())['authenticationMethod'], 'forms')

    def test_conflicts_and_broad_trust_block_activation(self):
        c = {'DOMAIN': 'lab.test', 'TRAEFIK_PROXY_IP': '172.20.0.2'}
        client = {'clientId': 'client', 'clientSecret': 'private-secret'}
        for key, value in (('trustedNetworks', '172.20.0.0/16'), ('oidcClientId', 'other'),
                           ('oidcAuthority', 'http://auth.lab.test/'), ('authenticationRequired', 'disabledForLocalAddresses'),
                           ('authenticationMethod', 'external'), ('oidcClientSecret', '********')):
            with self.subTest(key=key):
                api = API(); api.config[key] = value
                with self.assertRaises(h.SafetyError): r.plan(api, c, client, 'owner@lab.test')
                self.assertEqual(api.writes, [])

    def test_discovery_is_local_container_tls_without_api_credentials(self):
        issuer = 'https://auth.lab.test/application/o/radarr-oidc/'
        document = {'issuer': issuer, **{key: 'https://auth.lab.test/application/o/' + key
                    for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri')}}
        with patch.object(h, 'compose', return_value=json.dumps(document)) as compose:
            r.discovery({'DOMAIN': 'lab.test'}, issuer)
            self.assertNotIn('--insecure', compose.call_args.args)
            self.assertNotIn('--location', compose.call_args.args)
            self.assertEqual(compose.call_args.args[1:5], ('media', 'exec', '-T', 'radarr'))
        document['token_endpoint'] = 'http://auth.lab.test/token'
        with patch.object(h, 'compose', return_value=json.dumps(document)), self.assertRaises(h.SafetyError):
            r.discovery({'DOMAIN': 'lab.test'}, issuer)
