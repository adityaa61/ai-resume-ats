"""Exercise signup validation without creating accounts or sending email."""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from frontend.services import supabase_client


class SignupFormTests(unittest.TestCase):
    def setUp(self):
        self.signup = self.enterContext(patch.object(supabase_client, 'sign_up_with_password'))
        self.enterContext(patch.object(supabase_client, 'google_oauth_url', return_value={'error': 'Not configured'}))
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'frontend/streamlit_app.py')).run()
        self.assertFalse(self.app.exception)

    def submit(self, password='test-password', confirmation='test-password', email='user@example.com'):
        self.app.text_input(key='signup_email').set_value(email)
        self.app.text_input(key='signup_pw').set_value(password)
        self.app.text_input(key='signup_pw_confirm').set_value(confirmation)
        next(button for button in self.app.button if button.label == 'Create account').click().run()
        self.assertFalse(self.app.exception)

    def test_mismatch_is_blocked_before_contacting_supabase(self):
        self.submit(confirmation='different-password')
        self.signup.assert_not_called()
        self.assertTrue(any('Passwords do not match' in item.value for item in self.app.error))

    def test_confirmation_is_required(self):
        self.submit(confirmation='')
        self.signup.assert_not_called()
        self.assertTrue(any('Please confirm your password' in item.value for item in self.app.error))

    def test_short_password_is_blocked(self):
        self.submit(password='short', confirmation='short')
        self.signup.assert_not_called()
        self.assertTrue(any('at least 6 characters' in item.value for item in self.app.error))

    def test_matching_passwords_submit_once_and_show_confirmation_message(self):
        self.signup.return_value = {'pending_confirmation': True, 'email': 'user@example.com'}
        self.submit(email=' user@example.com ')
        self.signup.assert_called_once_with('user@example.com', 'test-password')
        self.assertTrue(any('Check your inbox' in item.value for item in self.app.info))


if __name__ == '__main__':
    unittest.main()
