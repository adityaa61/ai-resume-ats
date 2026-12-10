"""Guest credentials permit temporary analysis/export, never account access."""
import time
import unittest
from uuid import UUID
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import jwt

from backend.api import auth, guest
from backend.api.routes import router


RESULT = {
    'ats_score': 70,
    'component_scores': {'formatting': 15, 'keywords': 20, 'content': 15,
                         'skill_validation': 10, 'ats_compatibility': 10},
    'issues_summary': [], 'detailed_feedback': [], 'strengths': ['Project evidence'],
    'warnings': [], 'jd_comparison': {'match_percentage': 67.5, 'semantic_similarity': .7,
        'matched_keywords': ['Python'], 'missing_keywords': ['SQL'], 'skills_gap': ['SQL']},
}


class GuestAccessTests(unittest.TestCase):
    def setUp(self):
        self.account_secret = 'offline-test-account-secret-at-least-32-bytes'
        self.enterContext(patch.object(auth, 'SUPABASE_URL', 'https://auth.example.invalid'))
        self.enterContext(patch.object(auth, 'SUPABASE_JWT_SECRET', self.account_secret))
        self.enterContext(patch.multiple(guest, GUEST_ANALYSES_PER_HOUR=5, GUEST_PDFS_PER_HOUR=10,
            GUEST_GLOBAL_ANALYSES_PER_HOUR=30, GUEST_GLOBAL_PDFS_PER_HOUR=100,
            GUEST_SESSIONS_PER_MINUTE=30))
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.state.nlp = object()
        self.app.state.embedder = object()
        self.client = self.enterContext(TestClient(self.app))
        self.parse = self.enterContext(patch(
            'backend.services.resume_parser.parse_resume_file', return_value=('Synthetic resume', {})))
        self.analyze = self.enterContext(patch(
            'backend.services.resume_analyzer.analyze_full_resume', return_value=RESULT))
        self.save = self.enterContext(patch(
            'backend.database.supabase_db.save_analysis', new_callable=AsyncMock, return_value='saved'))

    def session(self):
        response = self.client.post('/api/v1/guest-session')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()

    def headers(self, session=None):
        return {'X-Guest-Token': (session or self.session())['guest_token']}

    def upload(self, headers):
        return self.client.post('/api/v1/analyze-resume', headers=headers,
            files={'resume': ('resume.pdf', b'synthetic', 'application/pdf')},
            data={'job_description': 'Python and SQL'})

    def account_headers(self):
        token = jwt.encode({'sub': 'account-owner', 'aud': 'authenticated',
            'iss': 'https://auth.example.invalid/auth/v1', 'exp': int(time.time()) + 300},
            self.account_secret, algorithm='HS256')
        return {'Authorization': f'Bearer {token}'}

    def test_distinct_temporary_ids_are_not_supabase_accounts(self):
        first, second = self.session(), self.session()
        self.assertEqual(UUID(first['guest_id']).version, 4)
        self.assertNotEqual(first['guest_id'], second['guest_id'])
        self.assertAlmostEqual(first['expires_at'] - time.time(), 3600, delta=2)
        self.save.assert_not_called()

    def test_guest_analysis_returns_jd_results_and_never_saves_to_database(self):
        response = self.upload(self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['jd_comparison']['match_percentage'], 67.5)
        self.assertEqual(self.analyze.call_args.kwargs['job_description'], 'Python and SQL')
        self.save.assert_not_called()

    def test_account_analysis_still_saves_using_verified_account_id(self):
        response = self.upload({**self.headers(), **self.account_headers()})
        self.assertEqual(response.status_code, 200)
        self.save.assert_awaited_once()
        self.assertEqual(self.save.call_args.args[0], 'account-owner')
        self.assertFalse(self.app.state.guest_sessions._usage)

    def test_missing_or_forged_credentials_stop_before_model_work(self):
        for headers in ({}, {'X-Guest-ID': self.session()['guest_id']},
                        {'X-Guest-Token': 'forged'}):
            with self.subTest(headers=list(headers)):
                self.assertEqual(self.upload(headers).status_code, 401)
        self.parse.assert_not_called()
        self.analyze.assert_not_called()

    def test_modified_expired_and_old_server_tokens_are_rejected(self):
        session = self.session()
        manager = self.app.state.guest_sessions
        expired = jwt.encode({'sub': session['guest_id'], 'aud': manager.audience,
            'iss': manager.issuer, 'iat': int(time.time()) - 4000,
            'exp': int(time.time()) - 1}, manager._secret, algorithm='HS256')
        changed = session['guest_token'].split('.')
        changed[1] = changed[1][::-1]
        for token in (expired, '.'.join(changed)):
            response = self.upload({'X-Guest-Token': token})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers['x-guest-session-expired'], 'true')
        self.app.state.guest_sessions = guest.GuestSessions()
        self.assertEqual(self.upload(self.headers(session)).status_code, 401)
        self.analyze.assert_not_called()

    def test_invalid_account_authorization_cannot_downgrade_to_guest(self):
        for authorization in ('Bearer broken', 'Basic broken', 'Bearer'):
            self.assertEqual(self.upload({**self.headers(), 'Authorization': authorization}).status_code, 401)
        self.analyze.assert_not_called()
        self.save.assert_not_called()

    def test_guest_tokens_never_allow_history_read_delete_or_saved_pdf(self):
        session = self.session()
        for headers in (self.headers(session), {'Authorization': f"Bearer {session['guest_token']}"}):
            self.assertEqual(self.client.get('/api/v1/history', headers=headers).status_code, 401)
            self.assertEqual(self.client.delete('/api/v1/history/entry', headers=headers).status_code, 401)
            self.assertEqual(self.client.get('/api/v1/history/entry/pdf', headers=headers).status_code, 401)

    def test_guest_pdf_generation_works_and_has_a_separate_quota(self):
        headers = self.headers()
        response = self.upload(headers)
        with patch('backend.services.report_generator.generate_html_reports', return_value={}), patch(
            'backend.services.pdf_export.generate_combined_pdf', return_value=b'%PDF-synthetic'):
            pdf = self.client.post('/api/v1/generate-pdf', headers=headers, json=response.json())
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.content, b'%PDF-synthetic')
        self.assertEqual(pdf.headers['content-type'], 'application/pdf')
        usage = self.app.state.guest_sessions._usage
        self.assertEqual(sorted(len(events) for events in usage.values()), [1, 1])
        self.save.assert_not_called()

    def test_per_guest_quota_is_consumed_once_and_rejects_before_inference(self):
        with patch.object(guest, 'GUEST_ANALYSES_PER_HOUR', 1):
            headers = self.headers()
            self.assertEqual(self.upload(headers).status_code, 200)
            response = self.upload(headers)
            self.assertEqual(response.status_code, 429)
            self.assertGreater(int(response.headers['retry-after']), 0)
            self.analyze.assert_called_once()
            self.assertEqual(self.upload(self.headers()).status_code, 200)

    def test_new_guest_id_does_not_bypass_shared_capacity(self):
        with patch.object(guest, 'GUEST_GLOBAL_ANALYSES_PER_HOUR', 1):
            self.assertEqual(self.upload(self.headers()).status_code, 200)
            self.assertEqual(self.upload(self.headers()).status_code, 429)
            self.analyze.assert_called_once()
            # Account use does not consume guest capacity.
            self.assertEqual(self.upload(self.account_headers()).status_code, 200)

    def test_session_issuance_is_rate_limited(self):
        with patch.object(guest, 'GUEST_SESSIONS_PER_MINUTE', 1):
            self.session()
            response = self.client.post('/api/v1/guest-session')
            self.assertEqual(response.status_code, 429)
            self.assertIn('retry-after', response.headers)

    def test_old_quota_entries_expire(self):
        sessions = guest.GuestSessions()
        with patch.object(guest, 'GUEST_ANALYSES_PER_HOUR', 1), patch.object(
            guest.time, 'monotonic', return_value=100):
            sessions.consume('first', 'analysis')
        with patch.object(guest.time, 'monotonic', return_value=3701):
            sessions.consume('second', 'analysis')
        self.assertEqual(list(sessions._usage), [('second', 'analysis')])
        self.assertEqual(len(sessions._global['analysis']), 1)


if __name__ == '__main__':
    unittest.main()
