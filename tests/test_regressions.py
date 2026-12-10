"""Offline regression coverage for parser, scoring, API, history and UI fixes."""
import json
import io
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch

import httpx
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.auth import get_current_user
from backend.api.guest import Visitor, analysis_visitor, pdf_visitor
from backend.api.routes import router
from backend.database import supabase_db
from backend.services import ats_scorer, groq_parser
from backend.services.jd_matcher import calculate_match_percentage
from backend.services.report_generator import generate_html_reports
from backend.services.resume_parser import validate_file
from backend.utils.file_utils import get_default_grammar_results, get_default_location_results
from frontend.components.action_items import _collect_action_items
from frontend.components.detailed_feedback import _group_by_severity


class ParserTests(unittest.TestCase):
    def parse_with(self, responses):
        with patch.object(groq_parser, '_get_client', return_value=object()), patch.object(
            groq_parser, '_call_groq', side_effect=responses
        ) as call:
            result = groq_parser.parse_resume('Synthetic resume')
        return result, call.call_count

    def test_valid_json_does_not_trigger_retry(self):
        result, calls = self.parse_with(['{"skills": ["Python"]}'])
        self.assertEqual(calls, 1)
        self.assertEqual(result['skills'], ['Python'])

    def test_invalid_first_response_retries(self):
        result, calls = self.parse_with(['not JSON', '{"skills": ["SQL"]}'])
        self.assertEqual(calls, 2)
        self.assertEqual(result['skills'], ['SQL'])

    def test_json_array_is_not_a_resume_object(self):
        self.assertIsNone(groq_parser._try_parse_json('[]'))
        self.assertIsNone(groq_parser._try_parse_json('null'))

    def test_exhausted_retry_does_not_expose_model_response(self):
        with self.assertRaises(ValueError) as error:
            self.parse_with(['private resume content', 'private resume content'])
        self.assertNotIn('private resume content', str(error.exception))

    def test_malformed_nested_fields_are_normalized(self):
        result = groq_parser._validate_resume_result({
            'skills': ['Python', 'python', None, {}],
            'professional_summary': {'invalid': True},
            'experience': ['invalid', {'description': None, 'duration_months': 'bad'}],
            'projects': [None, {'title': None, 'description': None, 'technologies': ['SQL', None]}],
            'education': [{'degree': None}],
        })
        self.assertEqual(result['skills'], ['Python'])
        self.assertEqual(result['professional_summary'], '')
        self.assertEqual(result['experience'][0]['description'], '')
        self.assertEqual(result['experience'][0]['duration_months'], 0)
        self.assertEqual(result['projects'][0]['technologies'], ['SQL'])
        self.assertEqual(result['education'][0]['degree'], '')


class ScoringAndDisplayTests(unittest.TestCase):
    def test_unavailable_grammar_does_not_award_content_points(self):
        self.assertEqual(ats_scorer._calc_content_score('Plain text.', [], get_default_grammar_results()), 0)

    def test_overall_uses_displayed_components_without_fake_grammar_bonus(self):
        values = {'_calc_formatting_score': 12, '_calc_keywords_score': 15,
                  '_calc_content_score': 10, '_calc_skill_validation_score': 9,
                  '_calc_ats_compatibility_score': 14}
        patches = [patch.object(ats_scorer, name, return_value=value) for name, value in values.items()]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        result = ats_scorer.calculate_overall_score(
            text='text', parsed_resume={}, skills=[], keywords=[], action_verbs=[],
            skill_validation_results={}, grammar_results=get_default_grammar_results(),
            location_results=get_default_location_results(),
        )
        self.assertEqual(result['overall_score'], 60)
        self.assertNotIn('perfect_grammar', result['bonuses'])

    def test_java_substring_is_not_an_exact_skill_match(self):
        with patch.object(ats_scorer, '_calculate_semantic_similarity', return_value=0.1):
            matched, similarity = ats_scorer._skill_matches('Java', 'Built using JavaScript', Mock(), 0.6)
        self.assertFalse(matched)
        self.assertEqual(similarity, 0.1)

    def test_short_skill_and_punctuation_boundaries(self):
        self.assertEqual(ats_scorer._skill_matches('Go', 'Django backend', Mock(), 0.6), (False, 0))
        self.assertEqual(ats_scorer._skill_matches('C++', 'Used C++ for graphics', Mock(), 0.6), (True, 1))
        self.assertEqual(ats_scorer._skill_matches('ML', 'Applied machine learning', Mock(), 0.6), (True, 1))

    def test_jd_aliases_do_not_reduce_a_complete_match(self):
        self.assertEqual(calculate_match_percentage(['React'], ['React', 'ReactJS'], 1.0), 100)

    def test_empty_file_returns_three_values(self):
        valid, message, kind = validate_file(b'', 'empty.pdf')
        self.assertFalse(valid)
        self.assertIn('empty', message)
        self.assertIsNone(kind)

    def test_docx_is_recognized_when_windows_magic_reports_binary(self):
        document = Document()
        document.add_paragraph('Synthetic resume')
        buffer = io.BytesIO()
        document.save(buffer)
        with patch('backend.services.resume_parser.magic.from_buffer', return_value='application/octet-stream'):
            self.assertEqual(validate_file(buffer.getvalue(), 'resume.docx'), (True, '', 'docx'))

    def test_renamed_non_word_zip_is_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('xl/workbook.xml', '<workbook/>')
        with patch('backend.services.resume_parser.magic.from_buffer', return_value='application/zip'):
            self.assertFalse(validate_file(buffer.getvalue(), 'renamed.docx')[0])

    def test_moderate_feedback_remains_visible_and_sorts_before_low(self):
        analysis = {'detailed_feedback': [
            {'issue_title': 'Low', 'severity_level': 'Low', 'action_items': ['later']},
            {'issue_title': 'Moderate', 'severity_level': 'Moderate', 'action_items': ['first']},
        ]}
        self.assertEqual(len(_group_by_severity(analysis['detailed_feedback'])['medium']), 1)
        self.assertEqual(_collect_action_items(analysis)[0], ('medium', 'Moderate', 'first'))

    def test_reports_do_not_claim_grammar_was_checked(self):
        report = generate_html_reports({'ats_score': 50})['skill_report']
        self.assertIn('Not performed', report)
        self.assertNotIn('No grammar or spelling errors detected.', report)


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    def mock_client(self, handler):
        client_type = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        factory = lambda: client_type(transport=transport)
        self.enterContext(patch.object(supabase_db.httpx, 'AsyncClient', side_effect=factory))
        self.enterContext(patch.object(supabase_db, 'SUPABASE_URL', 'https://database.example.invalid'))
        self.enterContext(patch.object(supabase_db, '_get_headers', return_value={'Prefer': 'return=representation'}))

    async def test_deleting_missing_record_returns_false(self):
        self.mock_client(lambda request: httpx.Response(200, json=[]))
        self.assertFalse(await supabase_db.delete_analysis('missing', 'owner'))

    async def test_delete_filters_by_owner_and_confirms_deleted_record(self):
        def handler(request):
            self.assertEqual(request.url.params['user_id'], 'eq.owner')
            self.assertEqual(request.url.params['id'], 'eq.entry')
            return httpx.Response(200, json=[{'id': 'entry'}])
        self.mock_client(handler)
        self.assertTrue(await supabase_db.delete_analysis('entry', 'owner'))

    async def test_save_preserves_nested_jd_match(self):
        def handler(request):
            body = json.loads(request.content)
            self.assertEqual(body['keyword_match'], 67.5)
            return httpx.Response(201, json=[{'id': 'saved'}])
        self.mock_client(handler)
        self.assertEqual(await supabase_db.save_analysis('owner', 'resume.pdf', {
            'ats_score': 72, 'jd_comparison': {'match_percentage': 67.5},
        }), 'saved')

    async def test_history_failure_is_not_presented_as_empty_history(self):
        self.mock_client(lambda request: httpx.Response(503, json={'message': 'unavailable'}))
        with self.assertRaises(httpx.HTTPStatusError):
            await supabase_db.get_user_history('owner')

    async def test_single_analysis_lookup_filters_by_id_and_owner(self):
        def handler(request):
            self.assertEqual(request.url.params['id'], 'eq.entry')
            self.assertEqual(request.url.params['user_id'], 'eq.owner')
            self.assertEqual(request.url.params['limit'], '1')
            return httpx.Response(200, json=[{'analysis_result': {'ats_score': 70}}])
        self.mock_client(handler)
        self.assertEqual(await supabase_db.get_analysis('entry', 'owner'), {'ats_score': 70})


class ApiTests(unittest.TestCase):
    def make_app(self, authenticated=True):
        app = FastAPI()
        app.include_router(router)
        app.state.nlp = object()
        app.state.embedder = object()
        if authenticated:
            app.dependency_overrides[get_current_user] = lambda: 'owner'
            app.dependency_overrides[analysis_visitor] = lambda: Visitor(user_id='owner')
            app.dependency_overrides[pdf_visitor] = lambda: Visitor(user_id='owner')
        return app

    def test_analysis_returns_strengths_warnings_and_saved_jd_match(self):
        issue = {'issue_title': 'Missing summary', 'severity_level': 'Low', 'ats_impact': 'Low',
                 'explanation': 'Missing', 'where_it_appears': 'Top', 'how_to_fix': 'Add a summary',
                 'action_items': ['Write a summary'], 'example_improvement': 'Summary text'}
        result = {'ats_score': 70, 'component_scores': {'formatting': 15, 'keywords': 20,
                  'content': 15, 'skill_validation': 10, 'ats_compatibility': 10},
                  'issues_summary': ['Missing summary'], 'detailed_feedback': [issue],
                  'strengths': ['Project evidence'], 'warnings': ['Grammar not checked'],
                  'jd_comparison': {'match_percentage': 67.5, 'semantic_similarity': 0.7,
                  'matched_keywords': ['Python'], 'missing_keywords': ['SQL'], 'skills_gap': ['SQL']}}
        with TestClient(self.make_app()) as client, patch(
            'backend.services.resume_parser.parse_resume_file', return_value=('Synthetic text', {})
        ), patch('backend.services.resume_analyzer.analyze_full_resume', return_value=result), patch(
            'backend.database.supabase_db.save_analysis', new_callable=AsyncMock, return_value='saved'
        ) as save:
            response = client.post('/api/v1/analyze-resume', files={'resume': ('resume.pdf', b'fake', 'application/pdf')})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['strengths'], ['Project evidence'])
        self.assertEqual(data['warnings'], ['Grammar not checked'])
        self.assertEqual(data['suggestions'], ['Add a summary'])
        self.assertEqual(save.call_args.args[2]['keyword_match'], 67.5)

    def test_history_requires_authentication(self):
        with TestClient(self.make_app(authenticated=False)) as client:
            self.assertEqual(client.get('/api/v1/history').status_code, 401)

    def test_saved_pdf_lookup_failure_returns_a_json_error(self):
        with TestClient(self.make_app()) as client, patch(
            'backend.database.supabase_db.get_analysis', new_callable=AsyncMock,
            side_effect=RuntimeError('database unavailable'),
        ):
            response = client.get('/api/v1/history/entry/pdf')
        self.assertEqual(response.status_code, 500)
        self.assertIn('Could not load', response.json()['detail'])

    def test_saved_pdf_missing_or_unowned_entry_is_not_found(self):
        with TestClient(self.make_app()) as client, patch(
            'backend.database.supabase_db.get_analysis', new_callable=AsyncMock, return_value=None,
        ):
            self.assertEqual(client.get('/api/v1/history/entry/pdf').status_code, 404)


if __name__ == '__main__':
    unittest.main()
