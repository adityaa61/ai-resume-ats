import os
from pathlib import Path

# Load .env from the project root (two levels up from this file) explicitly —
# load_dotenv() with no args relies on caller-frame inspection that can fail
# silently under uvicorn reload, leaving env vars unset.
try:
    from dotenv import load_dotenv
    _ENV_PATH = Path(__file__).resolve().parents[2] / '.env'
    load_dotenv(_ENV_PATH)
except ImportError:
    pass

#api metadata
APP_TITLE='ATS RESUME ANALYZER API'
APP_VERSION='1.0.0'
APP_DESCRIPTION='analyse resumes against job description using nlp + ml'

ALLOWED_ORIGINS = [
    origin.strip().rstrip('/')
    for origin in os.getenv(
        'ALLOWED_ORIGINS', 'http://localhost:8501,http://127.0.0.1:8501'
    ).split(',')
    if origin.strip()
]

#file 
MAX_FILE_SIZE_MB=5
MAX_FILE_SIZE_BYTES=MAX_FILE_SIZE_MB*1024*1024
MAX_PDF_PAGES = 20
MAX_DOCUMENT_TEXT_CHARS = 60_000
MAX_JOB_DESCRIPTION_CHARS = 20_000
MAX_DOCX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_REPORT_JSON_CHARS = 200_000

# Single-worker guest quotas. Shared limits still apply when guest IDs change.
GUEST_ANALYSES_PER_HOUR = max(1, int(os.getenv('GUEST_ANALYSES_PER_HOUR', '5')))
GUEST_PDFS_PER_HOUR = max(1, int(os.getenv('GUEST_PDFS_PER_HOUR', '10')))
GUEST_GLOBAL_ANALYSES_PER_HOUR = max(1, int(os.getenv('GUEST_GLOBAL_ANALYSES_PER_HOUR', '30')))
GUEST_GLOBAL_PDFS_PER_HOUR = max(1, int(os.getenv('GUEST_GLOBAL_PDFS_PER_HOUR', '100')))
GUEST_SESSIONS_PER_MINUTE = max(1, int(os.getenv('GUEST_SESSIONS_PER_MINUTE', '30')))

#Supported MIME types and their short names
SUPPORTED_MIME_TYPES = {
    'application/pdf': 'pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'docx',
}

SUPPORTED_EXTENSIONS = {'.pdf', '.docx'}

SPACY_MODEL_PRIMARY = os.getenv('SPACY_MODEL_PRIMARY', 'en_core_web_sm')
SPACY_MODEL_SECONDARY = os.getenv('SPACY_MODEL_SECONDARY', 'en_core_web_sm')
SENTENCE_TRANSFORMER_MODEL = os.getenv("SENTENCE_TRANSFORMER_MODEL", "all-MiniLM-L6-v2")
EMBEDDING_MODEL_REVISION = '1110a243fdf4706b3f48f1d95db1a4f5529b4d41'
EMBEDDING_MODEL_FILE = 'onnx/model_quint8_avx2.onnx'
MODEL_CACHE_DIR = Path(os.getenv(
    'MODEL_CACHE_DIR', str(Path(__file__).resolve().parents[2] / '.cache' / 'models')
))
GROQ_MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-20b')

# Score component weights — this is business logic treated as config
SCORE_WEIGHTS = {
    "formatting": 20, "keywords": 25, "content": 25,
    "skill_validation": 15, "ats_compatibility": 15,
}

JD_KEYWORD_WEIGHT=0.6
JD_SEMANTIC_WEIGHT=0.4

SUPABASE_URL       = os.getenv('SUPABASE_URL', '')
SUPABASE_KEY       = os.getenv('SUPABASE_KEY', '')          # service_role — DB writes (bypasses RLS)
SUPABASE_ANON_KEY  = os.getenv('SUPABASE_ANON_KEY', '')     # public anon — frontend auth calls
SUPABASE_JWT_SECRET= os.getenv('SUPABASE_JWT_SECRET', '')   # used by backend to verify access tokens
GROQ_API_KEY       = os.getenv('GROQ_API_KEY', '')


def validate_runtime_config() -> None:
    """Stop startup with actionable variable names, without logging secrets."""
    required = {
        'SUPABASE_URL': SUPABASE_URL,
        'SUPABASE_KEY': SUPABASE_KEY,
        'GROQ_API_KEY': GROQ_API_KEY,
    }
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise RuntimeError('Missing required backend environment variables: ' + ', '.join(missing))


