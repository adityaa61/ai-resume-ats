"""Check browser-session token refresh and sensitive-state cleanup offline."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from frontend.services import supabase_client


class SessionRefreshTests(unittest.TestCase):
    def setUp(self):
        self.state = {'access_token': 'old-access', 'refresh_token': 'old-refresh',
                      'user_id': 'owner', 'user_email': 'user@example.com'}
        self.enterContext(patch.object(supabase_client.st, 'session_state', self.state))
        self.client = Mock()
        self.enterContext(patch.object(supabase_client, 'get_client', return_value=self.client))

    def session(self):
        return SimpleNamespace(access_token='new-access', refresh_token='new-refresh',
                               user=SimpleNamespace(id='owner', email='user@example.com'))

    def test_refreshed_sdk_tokens_replace_stale_ui_tokens(self):
        self.client.auth.get_session.return_value = self.session()
        self.assertTrue(supabase_client.sync_auth_session())
        self.assertEqual(self.state['access_token'], 'new-access')
        self.assertEqual(self.state['refresh_token'], 'new-refresh')
        self.assertEqual(self.state['user_email'], 'user@example.com')
        self.assertNotIn('email', self.state)

    def test_missing_sdk_session_can_use_retained_refresh_token(self):
        self.client.auth.get_session.return_value = None
        self.client.auth.refresh_session.return_value = SimpleNamespace(session=self.session())
        self.assertTrue(supabase_client.sync_auth_session())
        self.client.auth.refresh_session.assert_called_once_with('old-refresh')
        self.assertEqual(self.state['access_token'], 'new-access')

    def test_failed_refresh_clears_cached_private_data(self):
        self.state.update({'scorer_analysis': {'private': 'resume'}, 'scorer_pdf_bytes': b'pdf',
                           '_supabase_client': self.client, 'signup_pw_confirm': 'password'})
        self.client.auth.get_session.side_effect = RuntimeError('expired')
        self.assertFalse(supabase_client.sync_auth_session())
        self.assertIsNone(self.state['access_token'])
        self.assertIsNone(self.state['refresh_token'])
        for key in ('scorer_analysis', 'scorer_pdf_bytes', '_supabase_client', 'signup_pw_confirm'):
            self.assertNotIn(key, self.state)
        self.assertIn('sign in again', self.state['auth_error'])

    def test_signed_out_user_does_not_attempt_a_refresh(self):
        self.state['access_token'] = None
        self.assertFalse(supabase_client.sync_auth_session())
        self.client.auth.get_session.assert_not_called()


if __name__ == '__main__':
    unittest.main()
