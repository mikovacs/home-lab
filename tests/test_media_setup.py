"""Mocked native APIs: additive plans preserve existing data and credentials."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/lib'))
import homelab as h
import media_setup as m


class FakeAPI:
    def __init__(self, app):
        self.app = app
        self.data = {} if app == 'qbittorrent' else []
        self.writes = []

    def request(self, method, path, data=None, **kwargs):
        if method == 'GET': return self.data
        self.writes.append((path, data))
        if self.app == 'qbittorrent': self.data[data['category']] = {'savePath': data['savePath']}
        else: self.data.append(data)


class MediaSetupTests(unittest.TestCase):
    def clients(self):
        return FakeAPI('qbittorrent'), {app: FakeAPI(app) for app in m.ROOTS}

    def test_first_run_rerun_and_partial_resume_only_create_missing_objects(self):
        qbit, arrs = self.clients()
        initial = m.plan(qbit, arrs)
        self.assertEqual(len(initial), 4)
        self.assertEqual(qbit.writes, [])
        # A previous attempt succeeded at the first category then disconnected.
        qbit.data['movies'] = {'savePath': m.CATEGORIES['movies']}
        remaining = m.plan(qbit, arrs)
        self.assertEqual(len(remaining), 3)
        m.apply(qbit, arrs, remaining)
        self.assertEqual(m.plan(qbit, arrs), [])
        m.apply(qbit, arrs, [])
        self.assertEqual(len(qbit.writes), 1)
        self.assertTrue(all(len(api.writes) == 1 for api in arrs.values()))
        self.assertTrue(all(path == '/rootfolder' for api in arrs.values() for path, _ in api.writes))

    def test_conflicting_later_category_blocks_all_writes(self):
        qbit, arrs = self.clients()
        qbit.data['tv'] = {'savePath': '/existing/do-not-move'}
        with self.assertRaises(h.SafetyError): m.plan(qbit, arrs)
        self.assertEqual(qbit.writes, [])
        self.assertTrue(all(not api.writes for api in arrs.values()))

    def test_changed_plan_and_duplicate_roots_refuse_mutation(self):
        qbit, arrs = self.clients()
        approved = m.plan(qbit, arrs)
        qbit.data['movies'] = {'savePath': m.CATEGORIES['movies']}
        with self.assertRaises(h.SafetyError): m.apply(qbit, arrs, approved)
        arrs['radarr'].data = [{'path': m.ROOTS['radarr']}] * 2
        with self.assertRaises(h.SafetyError): m.plan(qbit, arrs)
        self.assertEqual(qbit.writes, [])

    def test_password_and_cookie_only_travel_over_stdin(self):
        api = m.LocalAPI({}, 'qbittorrent')
        with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\nSet-Cookie: SID=private-session; HttpOnly\n\nOk.') as compose:
            api.login('admin', 'private-password')
            self.assertNotIn('private-password', repr(compose.call_args.args))
            self.assertIn('private-password', compose.call_args.kwargs['stdin_text'])
        with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\n\n{}') as compose:
            api.request('GET', '/torrents/categories')
            self.assertNotIn('private-session', repr(compose.call_args.args))
            self.assertIn('private-session', compose.call_args.kwargs['stdin_text'])
            self.assertNotIn('--location', compose.call_args.args)
            api.logout()
            self.assertNotIn('Cookie', api.headers)

    def test_redirect_and_failed_login_are_not_accepted(self):
        api = m.LocalAPI({}, 'qbittorrent')
        for response in ('HTTP/1.1 302 Found\nLocation: https://other.test\n\n',
                         'HTTP/1.1 200 OK\n\nFails.'):
            with patch.object(h, 'compose', return_value=response), self.assertRaises(h.SafetyError):
                api.login('admin', 'secret')
        self.assertEqual(api.headers, {})

    def test_pinned_qbittorrent_empty_success_still_requires_session_cookie(self):
        api = m.LocalAPI({}, 'qbittorrent')
        with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\nSet-Cookie: QBT_SID_8080=native+/session; HttpOnly\n\n'):
            api.login('admin', 'private-password')
        self.assertEqual(api.headers['Cookie'], 'QBT_SID_8080=native+/session')
        for response in ('HTTP/1.1 200 OK\n\n', 'HTTP/1.1 401 Unauthorized\n\n',
                         'HTTP/1.1 200 OK\nSet-Cookie: QBT_SID_9090=wrong-port\n\n'):
            with patch.object(h, 'compose', return_value=response), self.assertRaises(h.SafetyError):
                m.LocalAPI({}, 'qbittorrent').login('admin', 'private-password')

    def test_already_invalidated_logout_clears_credentials_but_server_errors_propagate(self):
        for status in (401, 403, 500):
            api = m.LocalAPI({}, 'qbittorrent'); api.headers['Cookie'] = 'QBT_SID_8080=test-session'
            with patch.object(h, 'compose', return_value=f'HTTP/1.1 {status} Error\n\n'):
                if status == 500:
                    with self.assertRaises(h.SafetyError): api.logout()
                else: api.logout()
            self.assertNotIn('Cookie', api.headers)

    def test_jellyfin_uses_current_authorization_not_legacy_token_headers(self):
        token = 'private-native-key-1234'
        api = m.LocalAPI({}, 'jellyfin', token)
        self.assertEqual(api.headers, {'Authorization': 'MediaBrowser Token="' + token + '"'})
        with patch.object(h, 'compose', return_value='HTTP/1.1 200 OK\n\n{}') as compose:
            api.request('GET', '/System/Configuration')
        self.assertNotIn(token, repr(compose.call_args.args))
        for invalid in ('bad-token-with-newline\n', 'bad-token-with-quote"', 'bad-token-with-null\x00'):
            with self.assertRaises(h.SafetyError): m.LocalAPI({}, 'jellyfin', invalid)
