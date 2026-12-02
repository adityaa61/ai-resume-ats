"""Check browser-session token refresh and sensitive-state cleanup offline."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx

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


    def test_temporary_network_failure_retains_session_and_private_data(self):
        self.state['scorer_analysis'] = {'private': 'resume'}
        self.client.auth.get_session.side_effect = httpx.ConnectError('offline')
        self.assertTrue(supabase_client.sync_auth_session())
        self.assertEqual(self.state['access_token'], 'old-access')
        self.assertEqual(self.state['refresh_token'], 'old-refresh')
        self.assertEqual(self.state['scorer_analysis'], {'private': 'resume'})
        self.assertNotIn('auth_error', self.state)


class PasswordAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.enterContext(patch.object(supabase_client, '_missing_config', return_value=None))
        self.enterContext(patch.object(supabase_client, 'get_client', return_value=self.client))
        self.enterContext(patch.object(supabase_client, 'SUPABASE_URL', 'https://auth.example.invalid'))
        self.enterContext(patch.object(supabase_client, 'SUPABASE_ANON_KEY', 'public-test-key'))
        self.settings = Mock()
        self.settings.json.return_value = {'mailer_autoconfirm': True}
        self.settings_request = self.enterContext(patch.object(supabase_client.httpx, 'get', return_value=self.settings))
        self.user = SimpleNamespace(id='owner', email='user@example.com')
        self.session = SimpleNamespace(access_token='access', refresh_token='refresh')

    def test_signin_trims_email_but_preserves_password_whitespace(self):
        self.client.auth.sign_in_with_password.return_value = SimpleNamespace(
            session=self.session, user=self.user)
        result = supabase_client.sign_in_with_password(' user@example.com ', ' password ')
        self.client.auth.sign_in_with_password.assert_called_once_with(
            {'email': 'user@example.com', 'password': ' password '})
        self.assertEqual(result['user_id'], 'owner')
        self.assertEqual(result['access_token'], 'access')

    def test_missing_credentials_do_not_contact_supabase(self):
        for email, password in [(' ', 'password'), ('user@example.com', '')]:
            with self.subTest(email=email):
                self.assertIn('error', supabase_client.sign_in_with_password(email, password))
        self.client.auth.sign_in_with_password.assert_not_called()

    def test_signup_without_session_does_not_claim_confirmation_email_or_success(self):
        self.client.auth.sign_up.return_value = SimpleNamespace(session=None, user=self.user)
        result = supabase_client.sign_up_with_password(' user@example.com ', 'password')
        self.client.auth.sign_up.assert_called_once_with({
            'email': 'user@example.com', 'password': 'password',
        })
        self.assertIn('try signing in', result['error'])
        self.assertNotIn('access_token', result)
        self.assertNotIn('pending_confirmation', result)

    def test_signup_with_confirmation_disabled_returns_session(self):
        self.client.auth.sign_up.return_value = SimpleNamespace(session=self.session, user=self.user)
        result = supabase_client.sign_up_with_password(' user@example.com ', ' password ')
        self.settings_request.assert_called_once_with(
            'https://auth.example.invalid/auth/v1/settings',
            headers={'apikey': 'public-test-key'}, timeout=10,
        )
        self.client.auth.sign_up.assert_called_once_with({'email': 'user@example.com', 'password': ' password '})
        self.assertEqual(result['access_token'], 'access')
        self.assertNotIn('pending_confirmation', result)

    def test_signup_is_blocked_before_email_can_be_sent_if_confirmation_enabled(self):
        self.settings.json.return_value = {'mailer_autoconfirm': False}
        result = supabase_client.sign_up_with_password('user@example.com', 'password')
        self.assertIn('temporarily unavailable', result['error'])
        self.client.auth.sign_up.assert_not_called()
        self.client.auth.resend.assert_not_called()

    def test_missing_confirmation_setting_does_not_send_signup_request(self):
        self.settings.json.return_value = {}
        self.assertIn('error', supabase_client.sign_up_with_password('user@example.com', 'password'))
        self.client.auth.sign_up.assert_not_called()

    def test_settings_network_failure_does_not_send_signup_request(self):
        self.settings_request.side_effect = httpx.ConnectError('offline')
        result = supabase_client.sign_up_with_password('user@example.com', 'password')
        self.assertIn('temporarily unavailable', result['error'])
        self.client.auth.sign_up.assert_not_called()

    def test_settings_http_failure_does_not_send_signup_request(self):
        response = httpx.Response(503, request=httpx.Request('GET', 'https://auth.example.invalid/auth/v1/settings'))
        self.settings_request.return_value = response
        result = supabase_client.sign_up_with_password('user@example.com', 'password')
        self.assertIn('temporarily unavailable', result['error'])
        self.client.auth.sign_up.assert_not_called()

    def test_signup_rejects_empty_email_and_short_password(self):
        for email, password in [(' ', 'password'), ('user@example.com', 'short')]:
            with self.subTest(email=email):
                self.assertIn('error', supabase_client.sign_up_with_password(email, password))
        self.client.auth.sign_up.assert_not_called()
        self.settings_request.assert_not_called()

    def test_unconfirmed_email_error_explains_required_action(self):
        error = Exception('Email not confirmed')
        error.code = 'email_not_confirmed'
        self.client.auth.sign_in_with_password.side_effect = error
        result = supabase_client.sign_in_with_password('user@example.com', 'password')
        self.assertIn('contact support', result['error'])

    def test_rate_limited_signup_explains_waiting(self):
        error = Exception('Rate limit exceeded')
        error.code = 'over_request_rate_limit'
        self.client.auth.sign_up.side_effect = error
        result = supabase_client.sign_up_with_password('user@example.com', 'password')
        self.assertIn('wait', result['error'])

    def test_sdk_handles_pkce_verifier_without_access_to_private_attributes(self):
        self.client.auth.exchange_code_for_session.return_value = SimpleNamespace(
            session=self.session, user=self.user)
        result = supabase_client.exchange_code_for_session('one-time-code')
        self.client.auth.exchange_code_for_session.assert_called_once_with({
            'auth_code': 'one-time-code', 'redirect_to': supabase_client.OAUTH_REDIRECT_URL,
        })
        self.assertEqual(result['access_token'], 'access')

if __name__ == '__main__':
    unittest.main()
