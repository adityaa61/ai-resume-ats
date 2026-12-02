"""Handle legacy callback errors without exposing an email-confirmation flow."""
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest
from frontend.services import supabase_client


class AuthCallbackTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.enterContext(patch.object(supabase_client, 'get_client', return_value=self.client))
        self.exchange = self.enterContext(patch.object(supabase_client, 'exchange_code_for_session'))
        self.enterContext(patch.object(supabase_client, 'ENABLE_GOOGLE_AUTH', False))
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'frontend/streamlit_app.py'))

    def run_app(self):
        self.app.run()
        self.assertFalse(self.app.exception)

    def test_initial_render_keeps_confirm_password_without_email_confirmation_controls(self):
        self.run_app()
        self.assertTrue(any(field.key == 'signup_pw_confirm' for field in self.app.text_input))
        self.assertFalse(any(field.key == 'confirmation_email' for field in self.app.text_input))
        self.assertFalse(any('Resend' in button.label for button in self.app.button))
        self.client.auth.sign_up.assert_not_called()
        self.client.auth.resend.assert_not_called()

    def test_expired_callback_offers_password_login_and_clears_only_auth_query_params(self):
        self.app.query_params.update({
            'error': 'access_denied', 'error_code': 'otp_expired',
            'error_description': 'arbitrary untrusted description',
            'code': 'do-not-exchange', 'view': 'landing',
        })
        self.run_app()
        self.assertTrue(any('email and password' in item.value for item in self.app.error))
        self.assertFalse(any('untrusted description' in item.value for item in self.app.error))
        self.assertEqual(dict(self.app.query_params), {'view': 'landing'})
        self.exchange.assert_not_called()
        self.client.auth.resend.assert_not_called()
        self.assertIsNone(self.app.session_state['access_token'])

    def test_unknown_callback_error_does_not_echo_url_description(self):
        self.app.query_params.update({'error': 'access_denied', 'error_description': 'untrusted content'})
        self.run_app()
        self.assertTrue(any('could not be completed' in item.value for item in self.app.error))
        self.assertFalse(any('untrusted content' in item.value for item in self.app.error))
        self.exchange.assert_not_called()


if __name__ == '__main__':
    unittest.main()
