import logging
import json
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from backend.api.auth import get_current_user
from backend.api.guest import Visitor, analysis_visitor, guest_sessions, pdf_visitor
from backend.models.schemas import AnalysisResponse, ComponentScores, JDComparison, SkillValidationDetails, IssueDetail
from backend.core.config import MAX_FILE_SIZE_BYTES, MAX_JOB_DESCRIPTION_CHARS, MAX_REPORT_JSON_CHARS
from backend.core.limits import processing_slot

logger = logging.getLogger('ats_resume_scorer')

router = APIRouter(prefix='/api/v1', tags=['Analysis'])

def _clean(text: str) -> str:
    for prefix in ('✅', '🌟', '❌', '⚠️', '📝', '🔴', '🟡', '🟢', '🟠', '👍'):
        text = text.lstrip(prefix)
    return text.strip()

@router.post('/guest-session')
async def create_guest_session(request: Request):
    return JSONResponse(guest_sessions(request).issue(), headers={'Cache-Control': 'no-store'})


@router.post('/analyze-resume', response_model=AnalysisResponse,
             dependencies=[Depends(analysis_visitor), Depends(processing_slot)])
async def analyze_resume(
    request: Request,
    resume: UploadFile = File(..., description='Resume file — PDF or DOCX, max 5 MB'),
    job_description: str = Form('', description='Job description text (optional)'),
    visitor: Visitor = Depends(analysis_visitor),
):
    nlp      = request.app.state.nlp
    embedder = request.app.state.embedder
    if len(job_description) > MAX_JOB_DESCRIPTION_CHARS:
        raise HTTPException(422, detail=f'Job descriptions must contain at most {MAX_JOB_DESCRIPTION_CHARS:,} characters.')
    try:
        file_bytes = await resume.read(MAX_FILE_SIZE_BYTES + 1)
        filename   = resume.filename or 'resume'

        from backend.services.resume_parser import parse_resume_file

        resume_text, _metadata = await run_in_threadpool(parse_resume_file, file_bytes, filename)
        logger.info(f"Parsed '{filename}': {len(resume_text)} chars extracted")

    except Exception as exc:
        logger.error(f'File parsing failed: {exc}')
        raise HTTPException(
            status_code=422,
            detail=f'Could not read or parse the resume: {exc}',
        )

    #Full Analysis Pipeline 
    try:
        from backend.services.resume_analyzer import analyze_full_resume
        
        result = await run_in_threadpool(
            analyze_full_resume,
            resume_text=resume_text,
            nlp=nlp,
            embedder=embedder,
            job_description=job_description
        )
    except Exception as exc:
        logger.error(f'Full analysis pipeline failed: {exc}')
        raise HTTPException(status_code=500, detail=f'Analysis pipeline failed: {exc}')

    #Extract jd_comparison details
    jd_comparison_result = None
    if result.get('jd_comparison'):
        jd_comparison_result = JDComparison(
            match_percentage=round(float(result['jd_comparison'].get('match_percentage', 0.0)), 1),
            semantic_similarity=round(float(result['jd_comparison'].get('semantic_similarity', 0.0)), 3),
            matched_keywords=result['jd_comparison'].get('matched_keywords', [])[:20],
            missing_keywords=result['jd_comparison'].get('missing_keywords', [])[:15],
            skills_gap=result['jd_comparison'].get('skills_gap', [])[:10],
        )

    # Convert detailed_feedback objects from prediction into what schema expects
    detailed_fb = [IssueDetail.model_validate(item) for item in result.get('detailed_feedback', [])]
    

    svd_raw = result.get('skill_validation_details') or {}
    skill_val_details = SkillValidationDetails(
        validated       = svd_raw.get('validated', []),
        unvalidated     = svd_raw.get('unvalidated', []),
        total           = svd_raw.get('total', 0),
        validated_count = svd_raw.get('validated_count', 0),
        validation_pct  = svd_raw.get('validation_pct', 0.0),
    )

    response = AnalysisResponse(
        ATS_score=result['ats_score'],
        component_scores=ComponentScores(**result['component_scores']),
        issues_summary=result['issues_summary'],
        detailed_feedback=detailed_fb,
        jd_match_analysis=jd_comparison_result,
        skill_validation_details=skill_val_details,

        # Retro-compatibility fields
        ats_score=result['ats_score'],
        keyword_match=jd_comparison_result.match_percentage if jd_comparison_result else 0.0,
        missing_keywords=result.get('missing_keywords', []),
        matched_keywords=result.get('matched_keywords', []),
        skills=list(result.get('skills', [])[:20]),
        jd_comparison=jd_comparison_result,
        interpretation=result.get('interpretation', ''),
        strengths=result.get('strengths', []),
        suggestions=[item.how_to_fix for item in detailed_fb],
        critical_issues=[item.issue_title for item in detailed_fb if item.severity_level.lower() in ('critical', 'high')],
        warnings=result.get('warnings', []),
    )


    if visitor.user_id:
        try:
            from backend.database.supabase_db import save_analysis
            saved_id = await save_analysis(visitor.user_id, filename, {**result, **response.model_dump()})
            if not saved_id:
                response.warnings.append('The analysis completed, but it could not be saved to your history.')
        except Exception as exc:
            logger.warning(f'History save failed (non-blocking): {exc}')
            response.warnings.append('The analysis completed, but it could not be saved to your history.')

    return response

@router.get('/health')
async def health_check(request: Request):
    """Health check — confirms models are loaded and the API is ready."""
    nlp_loaded = getattr(request.app.state, 'nlp', None) is not None
    embedder_loaded = getattr(request.app.state, 'embedder', None) is not None
    ready = nlp_loaded and embedder_loaded
    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            'status': 'healthy' if ready else 'starting',
            'nlp_loaded': nlp_loaded,
            'embedder_loaded': embedder_loaded,
        },
    )

@router.get('/history')
async def get_history(user_id: str = Depends(get_current_user)):
    """Return the signed-in user's past analyses (identity comes from the JWT)."""
    from backend.database.supabase_db import get_user_history
    try:
        return await get_user_history(user_id)
    except Exception as exc:
        logger.error(f'History fetch failed: {exc}')
        raise HTTPException(status_code=500, detail=f'Could not load history: {exc}')


@router.delete('/history/{analysis_id}')
async def delete_history_entry(
    analysis_id: str,
    user_id: str = Depends(get_current_user),
):
    """Delete one analysis from the signed-in user's history."""
    from backend.database.supabase_db import delete_analysis
    try:
        success = await delete_analysis(analysis_id, user_id)
        if not success:
            raise HTTPException(status_code=404, detail='Analysis not found or not owned by this user.')
        return {'status': 'deleted', 'id': analysis_id}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f'History delete failed: {exc}')
        raise HTTPException(status_code=500, detail=f'Could not delete: {exc}')
    

@router.post('/generate-pdf', dependencies=[Depends(pdf_visitor), Depends(processing_slot)])
async def generate_pdf(
    data: AnalysisResponse,
    visitor: Visitor = Depends(pdf_visitor),
):
    if len(data.model_dump_json()) > MAX_REPORT_JSON_CHARS:
        raise HTTPException(422, detail='The report is too large to export. Please reduce its content.')
    from backend.services.report_generator import generate_html_reports
    from backend.services.pdf_export import generate_combined_pdf
    from fastapi.responses import Response

    try:
        html_docs = await run_in_threadpool(generate_html_reports, data.model_dump())
        pdf_bytes = await run_in_threadpool(generate_combined_pdf, html_docs)

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": "attachment; filename=ats_report.pdf"
            }
        )
    except Exception as e:
        logger.error(f'Failed to generate PDF: {e}')
        raise HTTPException(status_code=500, detail=f"Failed to generate PDF: {e}")
    

@router.get('/history/{analysis_id}/pdf', dependencies=[Depends(processing_slot)])
async def generate_history_pdf(
    analysis_id: str,
    user_id: str = Depends(get_current_user),
):
    from backend.database.supabase_db import get_analysis
    from backend.services.report_generator import generate_html_reports
    from backend.services.pdf_export import generate_combined_pdf
    from fastapi.responses import Response

    try:
        analysis_data = await get_analysis(analysis_id, user_id)
        if not analysis_data:
            raise HTTPException(status_code=404, detail="Analysis not found")
        if len(json.dumps(analysis_data, ensure_ascii=False)) > MAX_REPORT_JSON_CHARS:
            raise HTTPException(422, detail='The report is too large to export. Please reduce its content.')
        html_docs = await run_in_threadpool(generate_html_reports, analysis_data)
        pdf_bytes = await run_in_threadpool(generate_combined_pdf, html_docs)

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=ats_report_{analysis_id}.pdf"
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f'Failed to generate PDF for history: {e}')
        raise HTTPException(status_code=500, detail="Could not load or generate this saved report. Please try again.")
