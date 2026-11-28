"""Preflight all batch mappings; recover ambiguous writes without duplicate imports."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_library_import import API, m, h

class BatchImportTests(unittest.TestCase):
    def test_fresh_conflict_partial_resume_and_no_search(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(h, 'check_media'):
            root = Path(tmp).resolve(); c = {'MEDIA_ROOT': str(root)}
            clients = {app: API(app) for app in ('radarr','sonarr')}
            entries = []
            for app in clients:
                path = m.ROOTS[app] + '/Reviewed title'
                (root / Path(path).relative_to('/data')).mkdir(parents=True)
                entries.append(dict(app=app,path=path,external_id=42,profile=1))
            bad = entries + [entries[0]]
            with self.assertRaises(h.SafetyError): m.batch_plan(c, clients, bad)
            self.assertFalse(any(api.writes for api in clients.values()))
            reviewed = m.batch_plan(c, clients, entries)
            original = clients['radarr'].request
            def lost(method,*args,**kwargs):
                value = original(method,*args,**kwargs)
                if method == 'POST': raise ConnectionError('Lost acknowledgement')
                return value
            with patch.object(clients['radarr'], 'request', side_effect=lost), self.assertRaises(ConnectionError):
                m.batch_apply(c, clients, entries, reviewed)
            m.batch_apply(c, clients, entries, m.batch_plan(c, clients, entries))
            m.batch_apply(c, clients, entries, m.batch_plan(c, clients, entries))
            self.assertEqual([len(api.writes) for api in clients.values()],[1,1])
            self.assertTrue(all(not api.writes[0][1]['monitored'] for api in clients.values()))
