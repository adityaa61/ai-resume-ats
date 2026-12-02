# Deploy on Render and Streamlit Community Cloud

Use **`ai-resume-ats/` as the GitHub repository root**. This is the folder that
already contains `.git`, `backend/`, `frontend/`, `Dockerfile`, and `render.yaml`.
The parent workspace contains local Python libraries and caches; do not upload it.

## 1. Prepare Supabase

1. Use the same Supabase project for both applications.
2. For a new database, run [`supabase/schema.sql`](supabase/schema.sql) in the
   Supabase SQL editor. It creates the analysis history table, index, and owner
   read policy. Existing tables are retained; check that their columns match the
   schema if you created them previously.
3. In **Authentication > Sign In / Providers > Email**, enable email/password
   signup and turn **Confirm email OFF**. This app checks that setting before
   creating accounts and expects immediate password signup without sending email.
4. Get the project URL, a publishable key (or legacy anon key), and a backend
   secret key (or legacy service-role key) from Supabase's project settings.

The backend key bypasses row level security and belongs only in Render. The
frontend uses the publishable/anon key. Backend routes verify the user's access
token and filter history by that authenticated user.

## 2. Deploy the backend on Render

Push the repository to GitHub, then open **Render > New > Blueprint** and select
that repository. Render reads [`render.yaml`](render.yaml).

**The Blueprint selects a paid `1c-2g` instance (2 GB RAM).** Review the displayed
cost before creating it. This is a starting size for spaCy, PyTorch and Sentence
Transformers; monitor memory under real workloads and increase it if necessary.
The 512 MB free instance is likely to run out of memory with these models. See
[Render's compute plan reference](https://render.com/docs/blueprint-spec.md#plan).

Supply the prompted environment variables:

| Variable | Value |
| --- | --- |
| `GROQ_API_KEY` | Your Groq API key |
| `SUPABASE_URL` | `https://your-project.supabase.co` |
| `SUPABASE_KEY` | Backend secret key or legacy service-role key |
| `ALLOWED_ORIGINS` | Your chosen `https://your-app.streamlit.app` URL, with no path |

For multiple origins, separate them with commas. You can choose the Streamlit
subdomain in advance and update this Render setting later if the URL changes.
Streamlit makes API calls from its server, so browser CORS is not used for those
calls; origins still control direct browser access to the API.

Additional backend settings:

| Variable | Default / when needed |
| --- | --- |
| `SUPABASE_JWT_SECRET` | Add in Render's Environment tab **only for HS256 access tokens**. ES256/RS256 use Supabase's public JWKS automatically. |
| `GROQ_MODEL` | `openai/gpt-oss-20b`; choose an available model for your Groq account |
| `PORT` | Render supplies this; Docker defaults to `10000` |
| `SPACY_MODEL_PRIMARY` | `en_core_web_md`, installed in the image |
| `SPACY_MODEL_SECONDARY` | `en_core_web_sm`, used only if separately installed as a fallback |
| `SENTENCE_TRANSFORMER_MODEL` | `all-MiniLM-L6-v2`, downloaded into the image |
| `HF_HOME` | `/opt/huggingface`, set by the Dockerfile |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` | `1` in Docker; runtime uses the built model cache |

Keep the model and cache settings at their defaults for this image. To switch
models, change the Docker build and dependencies to download the replacement,
then rebuild; changing only a runtime model name will fail in offline mode.
Do not copy Windows DLL paths or your local `.env` into Render.

The Docker build installs Linux libraries for PDF export and upload detection,
CPU-only PyTorch, the spaCy model, and the Sentence Transformer model. It checks
model inference and PDF generation before completing. Startup uses one Uvicorn
worker to avoid duplicate model allocations. The image runs as a non-root user.

If creating a **Web Service** manually instead of a Blueprint, select **Docker**,
leave Root Directory empty, use `./Dockerfile` with build context `.`, leave the
Docker command blank, select the compute plan, set the same variables, and set
the health check path to **`/api/v1/health`**. Docker supplies the start command.
See [Docker on Render](https://render.com/docs/docker).

After deployment, visit:

```text
https://your-backend.onrender.com/api/v1/health
```

It must return HTTP 200 with `status: healthy`, `nlp_loaded: true`, and
`embedder_loaded: true`. Save the base URL, without `/api/v1`, for the frontend.

## 3. Deploy the frontend on Streamlit Community Cloud

1. Open [Streamlit Community Cloud](https://share.streamlit.io/) and create an app
   from the same GitHub repository and branch.
2. Set the main file path to **`frontend/streamlit_app.py`**.
3. Choose **Python 3.13** in Advanced settings, matching the Docker image and the
   local dependency versions.
4. Paste [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) into
   the Secrets editor and replace all placeholders:

   ```toml
   BACKEND_URL = "https://your-backend.onrender.com"
   SUPABASE_URL = "https://your-project.supabase.co"
   SUPABASE_ANON_KEY = "your-publishable-or-anon-key"
   ENABLE_GOOGLE_AUTH = "false"
   AUTH_REDIRECT_URL = "https://your-app.streamlit.app"
   ```

5. Deploy and update Render's `ALLOWED_ORIGINS` with the final frontend origin.

Streamlit finds [`frontend/requirements.txt`](frontend/requirements.txt) beside
the entrypoint before looking at the root requirements file. Only frontend
dependencies are installed, without the backend's models or PDF libraries. The
shared theme and upload limit live in [`.streamlit/config.toml`](.streamlit/config.toml)
at the repository root. See Streamlit's
[dependency discovery](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies)
and [secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management).

Never add `SUPABASE_KEY`, `SUPABASE_JWT_SECRET`, or `GROQ_API_KEY` to frontend
secrets. Only Render uses those keys. Settings support environment variables,
flat Streamlit secrets, and the older `[backend]`, `[supabase]`, and
`[google_oauth]` sections; environment values take precedence.

## 4. Optional Google sign-in

Leave `ENABLE_GOOGLE_AUTH=false` for email/password only. To enable Google:

1. Configure the Google provider in Supabase. Use the callback URL shown in its
   provider settings in your Google OAuth client.
2. Set Supabase's Site URL to the deployed frontend and add that exact URL to
   **Authentication > URL Configuration > Redirect URLs**.
3. Set `ENABLE_GOOGLE_AUTH="true"` and `AUTH_REDIRECT_URL` to the deployed
   frontend URL in Streamlit secrets, then restart the app.

Browser reloads create a new Streamlit session and require signing in again.

## 5. Verify the deployed app

- Confirm the backend health endpoint reports both models loaded.
- Sign up, sign out, and sign back in with email/password.
- Upload a PDF or DOCX resume smaller than 5 MB and run an analysis.
- Run a second analysis with a job description.
- Generate and download the PDF report.
- Check that history persists and that another account cannot see or delete it.

Missing configuration stops backend startup with the missing variable names.
A Groq failure usually means a missing/invalid key, unavailable model, or rate
limit. Empty history or failed saves usually mean the Supabase schema or backend
key needs attention. HTTP 401 can indicate mismatched Supabase projects or an
HS256 project missing `SUPABASE_JWT_SECRET` on Render.

## Local development and checks

For a fresh setup, use Python 3.13, install `requirements.txt`, and copy
`.env.example` to `.env` before filling in your credentials. Keep any existing
`.env`; it may contain working credentials and Windows PDF/model-cache paths.
The spaCy model is included in the backend requirements. On Linux, install the
system packages listed in `Dockerfile`; on Windows, configure Pango DLLs using
[WeasyPrint's installation instructions](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#windows).

From the repository root, use separate terminals:

```bash
python -m uvicorn backend.main:app --reload --port 8000
python -m streamlit run frontend/streamlit_app.py
```

Run the offline regression suite:

```bash
python -m unittest discover -s tests -v
```

When Docker is available, check the actual production image locally:

```bash
docker build -t ats-resume-api .
docker run --rm -p 10000:10000 -e GROQ_API_KEY -e SUPABASE_URL -e SUPABASE_KEY -e SUPABASE_JWT_SECRET ats-resume-api
```

Export those variables into your shell first. Passing individual variables
avoids importing Windows-only cache/DLL paths from an existing `.env`. Open
`http://localhost:10000/api/v1/health` to check readiness.
