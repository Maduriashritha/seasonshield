# SeasonShield Backend V1 (frozen) + V2 (M1-M6) production container
# Build from repository root: docker build -t seasonshield-backend .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# libgomp1 is required by lightgbm/xgboost/scikit-learn OpenMP runtimes on slim Debian
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Install Python 3.12 ML + V1 runtime dependencies, then additive V2 + psycopg[binary]
COPY requirements-ml.txt /app/requirements-ml.txt
COPY backend/requirements-v2.txt /app/backend/requirements-v2.txt
RUN pip install --no-cache-dir -r /app/requirements-ml.txt \
    && pip install --no-cache-dir -r /app/backend/requirements-v2.txt

# Copy backend source, models, and runtime datasets (large >100MB SCADA CSVs excluded via .dockerignore)
COPY backend /app/backend

# Run as non-root user
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

WORKDIR /app/backend

EXPOSE 8000

# Single worker keeps RSS around ~270-300 MB (safer for 512 MB free-tier evaluation;
# increase workers only on >= 2 GB RAM instances).
CMD ["sh", "-c", "exec uvicorn app_v2:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
