# One image: the built frontend, the FastAPI app, and Hindsight's persistent memory service.
#
# The memory banks and the app's SQLite file both live under /data, which is the only thing that has
# to survive a restart. Mount a volume there. Nothing secret is baked in: every key arrives as an
# environment variable at run time, and .env / .hindsight.env are never copied into the image.

# ---------------------------------------------------------------- frontend
FROM node:22-bookworm-slim AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- runtime
FROM python:3.13-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_SYSTEM_PYTHON=0

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates libpq5 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv

# Hindsight 1.3.2 with embedded Postgres and local ONNX embeddings. Pinned: the memory layer's
# behaviour is part of what the app's numbers mean, so it does not float.
RUN uv venv /opt/hindsight-venv --python 3.13 \
 && uv pip install --python /opt/hindsight-venv/bin/python \
      "hindsight-api-slim[embedded-db,local-onnx]==1.3.2"

# The app's own dependencies: the zero-key set. No torch, no node.
COPY requirements.txt /app/requirements.txt
RUN python -m venv /app/.venv \
 && /app/.venv/bin/pip install --upgrade pip \
 && /app/.venv/bin/pip install -r /app/requirements.txt

COPY backend/ /app/backend/
COPY scripts/ /app/scripts/
COPY frontend/dist/ /app/frontend/dist/

RUN chmod +x /app/scripts/container_entrypoint.sh \
 && mkdir -p /data/app /data/hindsight \
 && chown -R 10001:10001 /data

ENV DATA_DIR=/data \
    APP_DIR=/app \
    APP_PY=/app/.venv/bin/python \
    HS_PY=/opt/hindsight-venv/bin/python \
    PORT=8010 \
    DB_PATH=/data/app/decision_intel.db \
    HINDSIGHT_BASE_URL=http://127.0.0.1:8888 \
    HINDSIGHT_BANK_PREFIX=decision-intel \
    MEMORY_BACKEND=hindsight \
    HOME=/data/hindsight

USER 10001
WORKDIR /app
EXPOSE 8010
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" > /dev/null || exit 1

ENTRYPOINT ["/app/scripts/container_entrypoint.sh"]
