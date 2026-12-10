# ATS Resume Scorer

A web app that scores resumes using a configurable rubric and compares them with job descriptions. Built with FastAPI + Streamlit, using Groq for structured information extraction, a small spaCy pipeline and quantized MiniLM embeddings for NLP, and Python rules for actionable feedback.

## What it does

1. Upload a resume (PDF / DOCX) and optionally paste a job description.
2. The backend parses the resume, extracts skills and experience, and compares them to the JD using semantic similarity.
3. You get a rubric score, a category breakdown (formatting, keywords, content, skill evidence, ATS compatibility), and rule-based suggestions. The score does not predict an employer's screening decision.
4. Analyze and export reports as a guest without signing up. Sign in to save future analyses to your account.

## Guest access

Visitors can analyze PDF/DOCX resumes, compare job descriptions, and download PDF
or text reports without signing in. The frontend requests a temporary UUID guest
ID and a server-signed token from `POST /api/v1/guest-session` on the first
analysis or PDF request. It keeps these credentials in Streamlit session state
and sends the token in `X-Guest-Token`. The backend verifies it before expensive
processing. Guest IDs are separate from Supabase account IDs and never grant
access to account history.

Guest results remain in the current Streamlit session and are not saved to
Supabase. Refreshing the browser starts a new Streamlit session; download reports
before leaving. Resume and job-description text still go to Groq for extraction.
Signing in saves subsequent analyses as usual; earlier guest results are not
automatically transferred into account history.

Guest tokens expire after one hour. A backend restart changes the in-memory
signing key; the frontend automatically starts a new guest session and retries
once if the old token is rejected before processing. Guest credentials never
replace invalid account credentials: a supplied account token must validate.
History reads, deletions, and saved-report downloads always require account auth.

Default rolling limits are 5 analysis attempts and 10 PDF attempts per guest per
hour, plus 30 guest analyses and 100 guest PDFs per hour across the backend.
Issuing guest sessions is limited to 30 per minute across the backend. New guest
IDs cannot bypass the shared limits. Rate-limited requests return HTTP 429 with
`Retry-After`; signed-in users retain the existing processing limits.

Optional backend environment variables (no new secrets or database changes):

| Setting | Default |
| --- | ---: |
| `GUEST_ANALYSES_PER_HOUR` | 5 |
| `GUEST_PDFS_PER_HOUR` | 10 |
| `GUEST_GLOBAL_ANALYSES_PER_HOUR` | 30 |
| `GUEST_GLOBAL_PDFS_PER_HOUR` | 100 |
| `GUEST_SESSIONS_PER_MINUTE` | 30 |

Quotas and signing keys are process-local and reset on restart. Keep the existing
single-worker deployment; a multi-worker or multi-instance deployment would need
a shared signing key and shared quota storage. The existing Dockerfile and
Streamlit entrypoint include guest mode automatically when redeployed.

## Tech stack

- **Frontend:** Streamlit
- **Backend:** FastAPI (Python)
- **NLP:** spaCy (`en_core_web_sm`), quantized ONNX `all-MiniLM-L6-v2` sentence embeddings (384 dimensions)
- **LLM:** Groq API (`openai/gpt-oss-20b` by default; override with `GROQ_MODEL`)
- **Auth + Database:** Supabase (email/password and Google OAuth)
- **PDF report export:** WeasyPrint + Jinja2

## Project structure

```
ai-resume-ats/
├── backend/              FastAPI app, NLP services, API routes
├── frontend/             Streamlit app, views, components
├── supabase/schema.sql   Database table and owner access policy
├── Dockerfile            Render backend image, Linux libraries and NLP models
├── render.yaml           Render backend Blueprint
├── .streamlit/           Cloud config and frontend secrets example
└── requirements.txt      Combined local development dependencies
```

## Setup

For hosting, deploy the FastAPI backend on Render using the `render.yaml`
Blueprint and the frontend on Streamlit Community Cloud with the entrypoint
`frontend/streamlit_app.py` and Python 3.13. Each has
its own dependency file and environment settings. The Render Blueprint uses the
free 512 MB instance. Embeddings run without PyTorch, using one CPU thread and
one sentence per inference. Analysis and PDF requests share one processing slot
to avoid overlapping memory peaks; health and history requests remain available.
Uploads remain limited to 5 MB. PDF resumes may contain up to 20 pages, extracted
resume text up to 60,000 characters, and job descriptions up to 20,000 characters.
DOCX archives may expand to at most 20 MB. These limits bound document processing
on the free instance; longer documents return an error instead of being truncated.

### 1. Clone and create a virtual environment

```bash
git clone <repo-url>
cd ai-resume-ats
python -m venv venv             # Use Python 3.13, matching deployment
source venv/bin/activate         # Windows: venv\Scripts\activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
python -m backend.download_models
```

WeasyPrint needs system libraries on Linux:

```bash
# Fedora
sudo dnf install -y cairo pango gdk-pixbuf2 libffi

# Debian / Ubuntu
sudo apt install -y libmagic1 libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core
```

### 3. Configure environment variables

For local development, create a `.env` file in the project root and add your
credentials below, plus `BACKEND_URL=http://localhost:8000`. For hosting, set
backend environment variables in Render and frontend settings in Streamlit's
Secrets editor using [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example).

You need:

- A **Supabase** project — obtain its URL, a backend secret key (`SUPABASE_KEY`), and a frontend publishable key (`SUPABASE_ANON_KEY`) from its API settings.
- A **Groq** API key from [console.groq.com](https://console.groq.com).
- A Supabase `public.analyses` table: use [`supabase/schema.sql`](supabase/schema.sql) for a new database.
- (Optional) Google OAuth set up in the Supabase dashboard if you want Google sign-in.

Google sign-in is hidden by default. After configuring its provider and redirect URL in Supabase, set `ENABLE_GOOGLE_AUTH=true` to display it.

Both applications read the project-root `.env`. `SUPABASE_ANON_KEY` accepts a publishable key (or legacy anon key); `SUPABASE_KEY` accepts a backend secret key (or legacy service-role key). `SUPABASE_JWT_SECRET` is only needed for HS256 access tokens; ES256/RS256 tokens are verified against Supabase's public JWKS. Streamlit secrets are also supported as an alternative to environment variables.

For password signup without confirmation emails, open Supabase **Authentication > Sign In / Providers > Email**, turn **Confirm email OFF**, and save. Keep the email provider and new-user signup enabled. Users sign up with an email, password, and matching **Confirm password**, and are signed in immediately. Later they sign in with their email and password. See [Supabase signup behavior](https://supabase.com/docs/reference/python/auth-signup).

The app checks Supabase's public auth settings before sending a signup request. If email confirmation is still enabled or settings cannot be checked, signup returns an error without creating an account or requesting an email. Removing UI controls or changing `.env` cannot disable Supabase's confirmation requirement; the dashboard change is required. The confirmation resend form has been removed.

`AUTH_REDIRECT_URL` is only used by optional Google OAuth. For local Google sign-in, set it to `http://localhost:8501` and allow that URL in Supabase's **Authentication > URL Configuration > Redirect URLs**. Browser reloads start a new Streamlit session and require signing in again.

### 4. Run the backend

From the project root:

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

The API is now at `http://localhost:8000`.

### 5. Run the frontend

In a new terminal (with the venv activated):

```bash
streamlit run frontend/streamlit_app.py
```

The app opens at `http://localhost:8501`.

## Notes for students

- **Never commit `.env` or `secrets.toml`** — they hold API keys. Both are in `.gitignore`; check before you push.
- `python -m backend.download_models` downloads the pinned quantized MiniLM model (~23 MB) and tokenizer. Docker does this during the build; startup uses local files and needs no model download.
- MiniLM retains semantic similarity, mean pooling and vector normalization. Quantization can slightly change similarities near scoring thresholds; the smaller spaCy model can change skills-gap suggestions. The score rubric and its weights are unchanged.
- `MODEL_CACHE_DIR` selects the embedding assets folder (default `.cache/models`; `/opt/ats-models` in Docker). Keep `SPACY_MODEL_PRIMARY=en_core_web_sm` for free hosting. Existing local `.env` files that selected `en_core_web_md` should update that setting.
- A working Groq key and available model are required for analysis. Resume/JD text is sent to Groq; results are saved to Supabase.
- Component maxima are 20/25/25/15/15. Their sum forms the base score, followed by skill-evidence bonuses and missing-JD-keyword penalties, capped at 100.
- Grammar and spelling are not checked. The content component uses action verbs and numeric achievements; no perfect-grammar bonus is awarded for an unavailable checker. Location privacy is not assessed and formatting is inferred from extracted text, not visual layout.

## Regression checks

```bash
python -m unittest discover -s tests -v
```

The Docker build also runs `python tests/memory_smoke.py` in a fresh process and
checks peak RAM against 512 MB while loading the real models, analyzing synthetic
documents and exporting PDFs. Groq and Supabase calls are stubbed for this check.
This is a representative workload check; monitor Render memory with real resumes.
On Windows this optional check also needs `pip install psutil`; Linux uses the
standard library's resource counters.

On Windows, PDF export also requires Pango DLLs (see [WeasyPrint's Windows installation guide](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#windows)). File-type detection requires libmagic DLLs; `python-magic-bin` provides them for Windows. The workspace's `LOCAL_SETUP.md` records the installed local runtime and startup commands.
