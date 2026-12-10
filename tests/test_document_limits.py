"""Bound document expansion, PDF pages, and expensive analysis/export input."""
import io
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PyPDF2 import PdfWriter

from backend.api.auth import get_current_user
from backend.api.guest import Visitor, analysis_visitor, pdf_visitor
from backend.api.routes import router
from backend.core.config import MAX_DOCUMENT_TEXT_CHARS, MAX_JOB_DESCRIPTION_CHARS, MAX_PDF_PAGES
from backend.services import resume_parser


class DocumentLimitTests(unittest.TestCase):
    def test_docx_archive_is_checked_before_expanding_large_contents(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('_rels/.rels', '<Relationships/>')
            archive.writestr('word/document.xml', 'x' * 1025)
        with patch.object(resume_parser, 'MAX_DOCX_UNCOMPRESSED_BYTES', 1024), patch.object(
            resume_parser.magic, 'from_buffer', return_value='application/zip',
        ):
            valid, message, _ = resume_parser.validate_file(buffer.getvalue(), 'resume.docx')
        self.assertFalse(valid)
        self.assertIn('expands', message)

    def test_too_many_pdf_pages_do_not_trigger_a_fallback_that_bypasses_the_limit(self):
        writer = PdfWriter()
        for _ in range(MAX_PDF_PAGES + 1):
            writer.add_blank_page(width=72, height=72)
        buffer = io.BytesIO()
        writer.write(buffer)
        with patch.object(resume_parser, '_extract_pdf_with_pypdf2') as fallback:
            with self.assertRaisesRegex(resume_parser.FileValidationError, 'at most'):
                resume_parser.extract_text_from_pdf(buffer.getvalue())
        fallback.assert_not_called()

    def test_long_docx_text_is_rejected_without_silent_truncation(self):
        document = Document()
        document.add_paragraph('x' * (MAX_DOCUMENT_TEXT_CHARS + 1))
        buffer = io.BytesIO()
        document.save(buffer)
        with self.assertRaisesRegex(resume_parser.FileValidationError, 'shorter resume'):
            resume_parser.parse_resume_file(buffer.getvalue(), 'resume.docx')


class ApiDocumentLimitTests(unittest.TestCase):
    def make_app(self):
        app = FastAPI()
        app.include_router(router)
        app.state.nlp = object()
        app.state.embedder = object()
        app.dependency_overrides[get_current_user] = lambda: 'owner'
        app.dependency_overrides[analysis_visitor] = lambda: Visitor(user_id='owner')
        app.dependency_overrides[pdf_visitor] = lambda: Visitor(user_id='owner')
        return app

    def test_long_jd_is_rejected_before_parsing_or_model_inference(self):
        with TestClient(self.make_app()) as client, patch.object(
            resume_parser, 'parse_resume_file',
        ) as parse:
            response = client.post(
                '/api/v1/analyze-resume',
                files={'resume': ('resume.pdf', b'placeholder', 'application/pdf')},
                data={'job_description': 'x' * (MAX_JOB_DESCRIPTION_CHARS + 1)},
            )
        self.assertEqual(response.status_code, 422)
        parse.assert_not_called()

    def test_oversized_report_is_rejected_before_rendering(self):
        data = {
            'ATS_score': 50, 'ats_score': 50,
            'component_scores': {'formatting': 10, 'keywords': 10, 'content': 10,
                                 'skill_validation': 10, 'ats_compatibility': 10},
            'issues_summary': [], 'detailed_feedback': [], 'warnings': ['x' * 200_001],
        }
        with TestClient(self.make_app()) as client, patch(
            'backend.services.report_generator.generate_html_reports',
        ) as render:
            response = client.post('/api/v1/generate-pdf', json=data)
        self.assertEqual(response.status_code, 422)
        render.assert_not_called()

    def test_oversized_saved_report_is_rejected_before_rendering(self):
        with TestClient(self.make_app()) as client, patch(
            'backend.database.supabase_db.get_analysis', new_callable=AsyncMock,
            return_value={'ats_score': 50, 'warnings': ['x' * 200_001]},
        ), patch('backend.services.report_generator.generate_html_reports') as render:
            response = client.get('/api/v1/history/entry/pdf')
        self.assertEqual(response.status_code, 422)
        render.assert_not_called()


if __name__ == '__main__':
    unittest.main()
