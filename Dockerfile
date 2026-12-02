FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/huggingface \
    MODEL_CACHE_DIR=/opt/ats-models \
    SPACY_MODEL_PRIMARY=en_core_web_sm \
    TOKENIZERS_PARALLELISM=false \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    PORT=10000

WORKDIR /app

# libmagic: upload detection; Pango/HarfBuzz/fonts: WeasyPrint PDF reports.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates libmagic1 libpango-1.0-0 libpangoft2-1.0-0 \
        libharfbuzz-subset0 libgomp1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements.txt
RUN python -m pip install -r backend/requirements.txt \
    && python -m pip check

COPY backend backend
COPY tests/memory_smoke.py tests/memory_smoke.py
# Fail the build if model downloads, file detection or PDF libraries are broken.
RUN mkdir -p "$HF_HOME" "$MODEL_CACHE_DIR" \
    && python -m backend.download_models \
    && python -c "import magic; from weasyprint import HTML; assert magic.from_buffer(b'%PDF-1.7', mime=True) == 'application/pdf'; assert HTML(string='<p>Ready</p>').write_pdf().startswith(b'%PDF-')"

# Exercise real model inference, document parsing and PDF export, with external
# API calls stubbed. Reject builds that exceed the free instance's RAM budget.
RUN python tests/memory_smoke.py

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /opt/huggingface /opt/ats-models

# Assets are baked into the image; restarting never needs another download.
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
USER appuser
EXPOSE 10000

# A single worker loads one copy of the models. Render supplies PORT.
CMD ["sh", "-c", "exec python -m uvicorn backend.main:app --host 0.0.0.0 --port \"${PORT:-10000}\" --workers 1 --limit-concurrency 8"]
