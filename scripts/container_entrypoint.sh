#!/usr/bin/env bash
# Boot the container: memory service first, then the app, with the frontend it serves.
#
#   DELPHIC_MODE=live       Hindsight + the app. Needs GEMINI_API_KEY in the environment.
#   DELPHIC_MODE=recorded   No memory service and no key: the stored demo run is seeded into SQLite
#                           and the app serves it, so a judge can click the whole flow.
#
# Everything durable lives under $DATA_DIR (default /data), which is the mount point for the volume:
#   $DATA_DIR/app/decision_intel.db        the app's scenarios, analyses, outcomes, guidance
#   $DATA_DIR/hindsight/                   Hindsight's embedded Postgres, its ingest log and models
#
# Nothing here reads .env or .hindsight.env. On a host the keys are environment variables only.
set -euo pipefail

: "${DATA_DIR:=/data}"
: "${PORT:=8010}"
: "${APP_DIR:=/app}"
: "${APP_PY:=/app/.venv/bin/python}"
: "${HS_BIN:=/opt/hindsight-venv/bin/hindsight-api}"
: "${DELPHIC_MODE:=live}"
: "${HINDSIGHT_PORT:=8888}"

export DB_PATH="${DB_PATH:-$DATA_DIR/app/decision_intel.db}"
export HINDSIGHT_BASE_URL="${HINDSIGHT_BASE_URL:-http://127.0.0.1:$HINDSIGHT_PORT}"
export HINDSIGHT_BANK_PREFIX="${HINDSIGHT_BANK_PREFIX:-decision-intel}"
export PYTHONUNBUFFERED=1

mkdir -p "$DATA_DIR/app" "$DATA_DIR/hindsight"

say() { printf '[boot] %s\n' "$*"; }

# ---------------------------------------------------------------- recorded mode
# No key, no memory service. The recording is real output from an earlier live run and the UI labels
# it as recorded, so a viewer is never told they are watching a live model.
if [ "$DELPHIC_MODE" = "recorded" ] || [ -z "${GEMINI_API_KEY:-}" ]; then
  if [ "$DELPHIC_MODE" = "live" ]; then
    say "GEMINI_API_KEY is not set, so this boot is the recorded demo rather than a live one"
  fi
  export MEMORY_BACKEND=dev
  export EMBEDDING_MODEL_DIR="${EMBEDDING_MODEL_DIR:-/nonexistent}"
  if [ ! -f "$DATA_DIR/app/.recorded-seeded" ]; then
    say "seeding the recorded demo run into $DB_PATH"
    "$APP_PY" "$APP_DIR/scripts/seed_demo.py" --db "$DB_PATH"
    touch "$DATA_DIR/app/.recorded-seeded"
  else
    say "recorded run already seeded, leaving the database alone"
  fi
  say "serving on 0.0.0.0:$PORT (recorded)"
  exec "$APP_PY" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --app-dir "$APP_DIR/backend"
fi

# ---------------------------------------------------------------- live mode
# Hindsight's embedded Postgres and its ONNX model cache live on the volume: a restart must not
# re-ingest 68 cases or re-download a model.
export HOME="$DATA_DIR/hindsight"
export HINDSIGHT_API_DATABASE_URL="${HINDSIGHT_API_DATABASE_URL:-pg0}"
export HINDSIGHT_API_EMBEDDINGS_PROVIDER="${HINDSIGHT_API_EMBEDDINGS_PROVIDER:-onnx}"
export HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID="${HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID:-intfloat/multilingual-e5-small}"
export HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS="${HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS:-384}"
export HINDSIGHT_API_RERANKER_PROVIDER="${HINDSIGHT_API_RERANKER_PROVIDER:-rrf}"
export HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION="${HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION:-false}"
export HINDSIGHT_API_RETAIN_EXTRACTION_MODE="${HINDSIGHT_API_RETAIN_EXTRACTION_MODE:-chunks}"
export HINDSIGHT_API_LLM_PROVIDER="${HINDSIGHT_API_LLM_PROVIDER:-gemini}"
export HINDSIGHT_API_LLM_MODEL="${HINDSIGHT_API_LLM_MODEL:-${LLM_MODEL:-gemini-3.5-flash-lite}}"
# one key can serve both processes; a second is better because they then do not share a per-minute cap
export HINDSIGHT_API_LLM_API_KEY="${HINDSIGHT_API_LLM_API_KEY:-$GEMINI_API_KEY}"

say "starting the memory service on $HINDSIGHT_BASE_URL (data under $HOME)"
cd "$DATA_DIR/hindsight"
"$HS_BIN" > "$DATA_DIR/hindsight/hindsight.log" 2>&1 &
HS_PID=$!
trap 'kill "$HS_PID" 2>/dev/null || true' INT TERM

up=0
for _ in $(seq 1 90); do
  if curl -fsS -m 2 -o /dev/null "$HINDSIGHT_BASE_URL/health"; then up=1; break; fi
  if ! kill -0 "$HS_PID" 2>/dev/null; then
    say "the memory service exited; last lines of its log:"
    tail -20 "$DATA_DIR/hindsight/hindsight.log" || true
    exit 1
  fi
  sleep 2
done
if [ "$up" != "1" ]; then
  say "the memory service did not answer /health within 180s; last lines of its log:"
  tail -20 "$DATA_DIR/hindsight/hindsight.log" || true
  exit 1
fi
say "memory service healthy"

# The 68 curated cases are retained into the case bank on first boot and skipped after that, because
# the ingest log is on the volume. It runs beside the app rather than in front of it: the analysis
# path also ingests what it needs, so blocking boot on 68 cases would only make the health check lie.
say "retaining the curated cases in the background (resumable; a first boot does a slice)"
"$APP_PY" "$APP_DIR/scripts/ingest_memory.py" --minutes "${INGEST_MINUTES:-6}" \
  >> "$DATA_DIR/hindsight/ingest.log" 2>&1 &

say "serving on 0.0.0.0:$PORT"
exec "$APP_PY" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --app-dir "$APP_DIR/backend"
