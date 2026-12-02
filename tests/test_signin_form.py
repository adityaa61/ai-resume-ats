"""Exercise sign-in and rerun behavior without using real accounts."""
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from frontend.services import supabase_client


class SigninFormTests(unittest.TestCase):
    def setUp(self):
        self.signin = self.enterContext(patch.object(supabase_client, 'sign_in_with_password'))
        self.enterContext(patch.object(supabase_client, 'ENABLE_GOOGLE_AUTH', False))
        self.enterContext(patch.object(supabase_client, 'sync_auth_session', return_value=True))
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'frontend/streamlit_app.py')).run()
        self.assertFalse(self.app.exception)

    def submit(self):
        self.app.text_input(key='signin_email').set_value(' user@example.com ')
        self.app.text_input(key='signin_pw').set_value(' password ')
        next(button for button in self.app.button if button.label == 'Sign in').click().run()
        self.assertFalse(self.app.exception)

    def test_successful_login_survives_rerun_and_displays_account(self):
        self.signin.return_value = {'access_token': 'access', 'refresh_token': 'refresh',
                                    'user_id': 'owner', 'email': 'user@example.com'}
        self.submit()
        self.signin.assert_called_once_with('user@example.com', ' password ')
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state['user_id'], 'owner')
        self.assertEqual(self.app.session_state['access_token'], 'access')
        self.assertTrue(any(button.label == 'Sign out' for button in self.app.button))

    def test_failed_login_displays_error_without_authenticating(self):
        self.signin.return_value = {'error': 'Wrong email or password'}
        self.submit()
        self.assertIsNone(self.app.session_state['access_token'])
        self.assertTrue(any('Wrong email or password' in error.value for error in self.app.error))


if __name__ == '__main__':
    unittest.main()
