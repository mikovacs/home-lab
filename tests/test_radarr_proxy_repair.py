"""Legacy hotfix keeps source edits narrow, repeatable and conflict refusing."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import radarr_proxy_repair as repair


class RepairTests(unittest.TestCase):
    def test_real_compose_changes_only_one_line_and_repeats_without_duplicates(self):
        root = Path(__file__).resolve().parents[1]
        for stack, service, field in (('infrastructure', 'traefik', 'ipv4_address'),
                                      ('media', 'radarr', 'RADARR__SERVER__TRUSTEDNETWORKS')):
            original = (root / 'stacks' / stack / 'compose.yaml').read_text()
            updated = repair.patched(original, service, '172.18.0.3')
            self.assertEqual(repair.patched(updated, service, '172.18.0.3'), updated)
            self.assertEqual(''.join(line for line in updated.splitlines(keepends=True) if field not in line), original)
            with self.assertRaises(RuntimeError): repair.patched(updated, service, '172.18.0.4')

    def test_ambiguous_and_public_targets_are_rejected(self):
        block = '  traefik:\n    networks:\n      proxy:\n        aliases: [auth.example.test]\n'
        for address in ('0.0.0.0', '127.0.0.1', '8.8.8.8', '172.18.0.0/16'):
            with self.subTest(address=address), self.assertRaises((RuntimeError, ValueError)):
                repair.patched(block, 'traefik', address)
        with self.assertRaises(RuntimeError): repair.patched(block + block, 'traefik', '172.18.0.3')

    def test_semantic_allowlist_preserves_unrelated_configuration(self):
        original = {'services': {'traefik': {'networks': {'proxy': {'aliases': ['auth.example.test']}}},
                                 'radarr': {'environment': {'PUID': '1000'}, 'volumes': ['existing:/data']},
                                 'sonarr': {'image': 'retained'}}}
        snapshot = deepcopy(original)
        result = repair.expected_model(original, 'radarr', '172.18.0.3')
        self.assertEqual(original, snapshot)
        self.assertEqual(result['services']['sonarr'], original['services']['sonarr'])
        self.assertEqual(result['services']['radarr']['volumes'], ['existing:/data'])
        self.assertEqual(result['services']['radarr']['environment'],
                         {'PUID': '1000', 'RADARR__SERVER__TRUSTEDNETWORKS': '172.18.0.3/32'})
