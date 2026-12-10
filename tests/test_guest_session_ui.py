"""Guest sessions survive reruns and support analysis and PDF downloads."""
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests
from streamlit.testing.v1 import AppTest

from frontend.services import api_client, guest_session
from frontend.views import scorer


class GuestCredentialsTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.enterContext(patch.object(guest_session.st, 'session_state', self.state))
        self.session = {'guest_id': 'temporary-id', 'guest_token': 'signed-token',
                        'expires_at': time.time() + 3600}
        self.create = self.enterContext(patch.object(api_client, 'create_guest_session', return_value=self.session))

    def test_reruns_reuse_one_guest_identity(self):
        self.assertEqual(guest_session.credentials(), {'guest_token': 'signed-token'})
        self.assertEqual(guest_session.credentials(), {'guest_token': 'signed-token'})
        self.create.assert_called_once()
        self.assertEqual(self.state['guest_session']['guest_id'], 'temporary-id')

    def test_expired_sessions_are_replaced(self):
        self.state['guest_session'] = {'guest_token': 'old', 'expires_at': 0}
        self.assertEqual(guest_session.credentials(), {'guest_token': 'signed-token'})
        self.create.assert_called_once()

    def test_signed_in_users_use_only_their_account_token(self):
        self.state['access_token'] = 'account-token'
        self.assertEqual(guest_session.credentials(), {'access_token': 'account-token'})
        self.create.assert_not_called()

    def test_backend_restart_retries_once_with_a_new_session(self):
        self.state['guest_session'] = {'guest_token': 'old', 'expires_at': time.time() + 3600}
        response = requests.Response()
        response.status_code = 401
        response.headers['X-Guest-Session-Expired'] = 'true'
        operation = Mock(side_effect=[requests.HTTPError(response=response), {'ats_score': 70}])
        self.assertEqual(guest_session.call_as_visitor(operation, value='resume'), {'ats_score': 70})
        self.assertEqual(operation.call_args_list[0].kwargs['guest_token'], 'old')
        self.assertEqual(operation.call_args_list[1].kwargs['guest_token'], 'signed-token')
        self.create.assert_called_once()

    def test_rate_limits_and_invalid_account_tokens_are_not_retried(self):
        for code, signed_in in ((429, False), (401, True)):
            with self.subTest(code=code):
                self.state['access_token'] = 'account-token' if signed_in else None
                response = requests.Response()
                response.status_code = code
                operation = Mock(side_effect=requests.HTTPError(response=response))
                with self.assertRaises(requests.HTTPError):
                    guest_session.call_as_visitor(operation)
                operation.assert_called_once()

    def test_api_client_sends_guest_header_without_bearer_header(self):
        upload = SimpleNamespace(name='resume.pdf', type='application/pdf', getvalue=lambda: b'resume')
        with patch.object(api_client.requests, 'post') as post:
            api_client.analyze_resume(upload, guest_token='signed-token')
            self.assertEqual(post.call_args.kwargs['headers'], {'X-Guest-Token': 'signed-token'})
            api_client.generate_pdf({}, guest_token='signed-token')
            self.assertEqual(post.call_args.kwargs['headers'], {'X-Guest-Token': 'signed-token'})
        self.assertEqual(api_client._auth_headers('account', 'guest'), {'Authorization': 'Bearer account'})


class GuestScorerUiTests(unittest.TestCase):
    def test_guest_can_analyze_and_download_pdf_without_login(self):
        upload = SimpleNamespace(name='resume.pdf')
        session = {'guest_id': 'temporary-id', 'guest_token': 'signed-token',
                   'expires_at': time.time() + 3600}
        with patch.object(scorer, '_render_upload_area', return_value=(upload, None, '')), \
             patch.object(scorer, 'display_results_dashboard'), \
             patch.object(api_client, 'create_guest_session', return_value=session) as create, \
             patch.object(api_client, 'analyze_resume', return_value={'ATS_score': 70}) as analyze, \
             patch.object(api_client, 'generate_pdf', return_value=b'%PDF-synthetic') as pdf:
            app = AppTest.from_string('from frontend.views.scorer import render\nrender()').run()
            self.assertFalse(app.exception)
            create.assert_not_called()
            self.assertTrue(any('Guest mode' in item.value for item in app.info))
            next(button for button in app.button if button.label.endswith('Analyze Resume')).click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state['scorer_analysis'], {'ATS_score': 70})
            analyze.assert_called_once_with(resume_file=upload, job_description='', guest_token='signed-token')
            next(button for button in app.button if button.label.endswith('Generate PDF Report')).click().run()
            self.assertFalse(app.exception)
            pdf.assert_called_once_with(analysis_data={'ATS_score': 70}, guest_token='signed-token')
            self.assertEqual(app.session_state['scorer_pdf_bytes'], b'%PDF-synthetic')
            create.assert_called_once()


if __name__ == '__main__':
    unittest.main()
