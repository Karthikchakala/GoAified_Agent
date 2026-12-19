FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    PYTHONPATH=/app

WORKDIR /app

# Install minimal system dependencies for scientific/nlp wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

# Pre-download spaCy model required by Microsoft Presidio
RUN python -m spacy download en_core_web_sm

# Copy application code, ingestion script, and policy corpus
COPY backend/app ./app
COPY scripts ./scripts
COPY data/policies ./data/policies

EXPOSE 8000

# Idempotent policy ingestion on startup, followed by FastAPI server
CMD ["sh", "-c", "python scripts/ingest_docs.py || echo '[WARN] Initial policy ingestion failed; server starting anyway'; exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
