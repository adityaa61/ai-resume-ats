"""Exercise real models, parsing, scoring and PDF export under a peak-RAM budget.

Run in a fresh backend environment, after python -m backend.download_models:
    python tests/memory_smoke.py
Groq and Supabase are stubbed so no documents leave this process.
"""
import io
import json
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update({
    'SUPABASE_URL': 'https://memory-test.invalid',
    'SUPABASE_KEY': 'memory-test-backend-key',
    'GROQ_API_KEY': 'memory-test-groq-key',
    'SPACY_MODEL_PRIMARY': 'en_core_web_sm',
    'OMP_NUM_THREADS': '1',
    'OPENBLAS_NUM_THREADS': '1',
    'TOKENIZERS_PARALLELISM': 'false',
})


def peak_mb() -> float:
    if sys.platform == 'win32':
        import psutil  # Local profiler only; Linux/Docker needs no extra package.
        return psutil.Process().memory_info().peak_wset / (1024 * 1024)
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def main() -> None:
    from docx import Document
    from fastapi.testclient import TestClient
    import numpy as np

    from backend.main import app

    parsed_resume = {
        'skills': ['Python', 'Data analysis', 'Machine learning', 'JavaScript', 'SQL'],
        'keywords': ['Python', 'SQL'], 'action_verbs': ['Built', 'Analyzed', 'Trained'],
        'professional_summary': 'Developer building data applications.',
        'email': 'test@example.invalid', 'phone': '0000000000',
        'projects': [{'title': 'Analytics', 'name': 'Analytics',
                      'description': 'Analyzed sales using pandas. Built APIs and trained scikit-learn models. ' * 50,
                      'technologies': ['Python', 'SQL']}],
        'experience': [{'job_title': 'Developer', 'duration_months': 12,
                        'description': 'Built reliable data pipelines and web APIs.'}],
        'education': [{'degree': 'Computer Science'}],
    }
    parsed_jd = {'keywords': ['Python', 'SQL'], 'required_skills': ['Python', 'SQL'],
                 'preferred_skills': ['Machine learning']}
    document = Document()
    document.add_heading('Synthetic Resume', 0)
    document.add_paragraph('Developer | test@example.invalid | 0000000000')
    document.add_heading('Experience', 1)
    document.add_paragraph('Built Python APIs and analyzed data using SQL and pandas. ' * 100)
    document.add_heading('Projects', 1)
    document.add_paragraph(parsed_resume['projects'][0]['description'])
    buffer = io.BytesIO()
    document.save(buffer)
    measurements = {}

    with TestClient(app) as client, patch(
        'backend.services.resume_analyzer.parse_resume', return_value=parsed_resume,
    ), patch(
        'backend.services.resume_analyzer.parse_job_description', return_value=parsed_jd,
    ), patch(
        'backend.database.supabase_db.save_analysis', new_callable=AsyncMock, return_value='memory-test',
    ) as save:
        health = client.get('/api/v1/health')
        assert health.status_code == 200, health.text
        assert health.json()['nlp_loaded'] and health.json()['embedder_loaded']
        session = client.post('/api/v1/guest-session')
        assert session.status_code == 200, session.text
        client.headers['X-Guest-Token'] = session.json()['guest_token']
        measurements['startup_peak_mb'] = round(peak_mb(), 1)
        vectors = app.state.embedder.encode([
            'Python developer building APIs and SQL data pipelines.',
            'Backend engineer developing Python web services with PostgreSQL.',
            'Writing recipes and baking sourdough bread.',
            'Long text stays within the model token limit. ' * 1000,
        ])
        assert vectors.shape == (4, 384)
        assert float(vectors[0] @ vectors[1]) > float(vectors[0] @ vectors[2]) + 0.2
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
        for _ in range(3):
            analysis = client.post(
                '/api/v1/analyze-resume',
                files={'resume': ('synthetic.docx', buffer.getvalue(),
                                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document')},
                data={'job_description': 'Python developer with SQL and machine learning experience.'},
            )
            assert analysis.status_code == 200, analysis.text
            result = analysis.json()
            assert 0 <= result['ats_score'] <= 100
            assert result['jd_comparison'] is not None
            assert result['skill_validation_details']['total'] == 5
            pdf = client.post('/api/v1/generate-pdf', json=result)
            assert pdf.status_code == 200, pdf.text
            assert pdf.content.startswith(b'%PDF-')
        # Include the longest allowed PDF, with actual PDF extraction and cache
        # cleanup rather than testing DOCX alone.
        from weasyprint import HTML
        from backend.core.config import MAX_PDF_PAGES
        sections = ''.join(
            f'<section><h2>Resume page {page + 1}</h2><p>'
            + 'Built Python APIs and SQL analytics. ' * 25 + '</p></section>'
            for page in range(MAX_PDF_PAGES)
        )
        source_pdf = HTML(string=(
            '<style>section { break-after: page } section:last-child { break-after: auto }</style>'
            + sections
        )).write_pdf()
        analysis = client.post(
            '/api/v1/analyze-resume', files={'resume': ('synthetic.pdf', source_pdf, 'application/pdf')},
            data={'job_description': 'Python developer with SQL and machine learning experience.'},
        )
        assert analysis.status_code == 200, analysis.text
        save.assert_not_called()
        measurements['analysis_and_pdf_peak_mb'] = round(peak_mb(), 1)
        assert 'torch' not in sys.modules, 'PyTorch was imported into the small runtime'
        assert 'sentence_transformers' not in sys.modules

    budget_mb = int(os.getenv('MEMORY_BUDGET_MB', '512'))
    measurements['budget_mb'] = budget_mb
    measurements['torch_loaded'] = False
    print(json.dumps(measurements, indent=2))
    assert peak_mb() < budget_mb, f'Peak RAM exceeded the {budget_mb} MB budget'


if __name__ == '__main__':
    main()
