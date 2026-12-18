#!/usr/bin/env bash
# The real thing, in one command: Hindsight persistent memory on embedded Postgres, the 70 curated
# cases retained into its case bank, and the app running against it. Safe to re-run: every step
# checks before it acts, so an interrupted run picks up where it stopped.
#
#   ./scripts/demo_real.sh              # install if needed, start memory, ingest, serve on :8010
#   PORT=9000 ./scripts/demo_real.sh    # another app port
#
# Needs one thing from you first: a Gemini API key in .hindsight.env (the script writes the file and
# tells you where). No key is asked for here and nothing is typed at a prompt.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8010}"
HINDSIGHT_PORT="${HINDSIGHT_PORT:-8888}"
HINDSIGHT_URL="http://127.0.0.1:$HINDSIGHT_PORT"
APP_URL="http://127.0.0.1:$PORT"
HINDSIGHT_PKG="hindsight-api-slim[embedded-db,local-onnx]==1.3.2"
INGEST_MINUTES="${INGEST_MINUTES:-30}"

# bin/ on macOS and Linux, Scripts/ on Windows shells
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) VENV_BIN="Scripts"; PY_NAME="python.exe" ;;
  *)                               VENV_BIN="bin";     PY_NAME="python" ;;
esac

HS_VENV="$ROOT/.hindsight-venv"
HS_BIN="$HS_VENV/$VENV_BIN/hindsight-api"
HS_PY="$HS_VENV/$VENV_BIN/$PY_NAME"
HS_ENV="$ROOT/.hindsight.env"
APP_VENV="$ROOT/.venv"
APP_PY="$APP_VENV/$VENV_BIN/$PY_NAME"

HS_PID=""
APP_PID=""

step() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok   %s\n' "$*"; }
note() { printf '        %s\n' "$*"; }
die() { printf '\nCANNOT START: %s\n' "$*" >&2; exit 1; }

cleanup() {
  [ -n "$APP_PID" ] && kill "$APP_PID" 2>/dev/null || true
  # only stop the memory service if this script started it
  [ -n "$HS_PID" ] && kill "$HS_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

cd "$ROOT"

# ---------------------------------------------------------------- 1. uv
step "1/7 checking for uv"
if ! command -v uv >/dev/null 2>&1; then
  cat >&2 <<'MSG'
uv is not on PATH. It installs the Python and the packages this needs, so it comes first:

    curl -LsSf https://astral.sh/uv/install.sh | sh
    # then open a new terminal, or: source "$HOME/.local/bin/env"

On a Mac with Homebrew, `brew install uv` works too. Run this script again afterwards.
MSG
  exit 1
fi
ok "uv $(uv --version 2>/dev/null | awk '{print $2}') at $(command -v uv)"

# ------------------------------------------------------------- 2. the memory service env file
step "2/7 the memory service env file"
if [ ! -f "$HS_ENV" ]; then
  cat > "$HS_ENV" <<'ENV'
# Hindsight's own settings. HINDSIGHT_API_LLM_API_KEY is the Gemini key Hindsight uses for its
# fact extraction; the app's key lives in .env. One free key can serve both, a second is better.
HINDSIGHT_API_LLM_PROVIDER=gemini
HINDSIGHT_API_LLM_MODEL=gemini-3.5-flash-lite
HINDSIGHT_API_LLM_API_KEY=your-key
HINDSIGHT_API_EMBEDDINGS_PROVIDER=onnx
HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID=intfloat/multilingual-e5-small
HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS=384
HINDSIGHT_API_RERANKER_PROVIDER=rrf
HINDSIGHT_API_DATABASE_URL=pg0
HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false
# chunks: store each case as-is instead of paying an LLM to extract facts from it
HINDSIGHT_API_RETAIN_EXTRACTION_MODE=chunks
ENV
  chmod 600 "$HS_ENV"
  ok "wrote ${HS_ENV#$ROOT/} from a template"
else
  ok "${HS_ENV#$ROOT/} already exists, left as it is"
  if ! grep -q '^HINDSIGHT_API_RETAIN_EXTRACTION_MODE=' "$HS_ENV"; then
    printf 'HINDSIGHT_API_RETAIN_EXTRACTION_MODE=chunks\n' >> "$HS_ENV"
    ok "added HINDSIGHT_API_RETAIN_EXTRACTION_MODE=chunks to it"
  fi
fi

# the app's own env, so a clean checkout has one
if [ ! -f "$ROOT/.env" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  ok "wrote .env from .env.example"
fi
if grep -qE '^GEMINI_API_KEY=$' "$ROOT/.env" 2>/dev/null; then
  note "note: GEMINI_API_KEY in .env is empty, so the app's analyses will report no model. Memory still works."
fi

# Test the value the way step 4 will see it: source the file, then read the variable. A grep for
# "^HINDSIGHT_API_LLM_API_KEY=" says nothing when the line is missing altogether, which is how a
# file without that line passed this check and then killed the service with
# "ValueError: LLM API key is required".
key_value="$( set +u; set -a; . "$HS_ENV" >/dev/null 2>&1; set +a; printf '%s' "${HINDSIGHT_API_LLM_API_KEY:-}" )"
key_value="$(printf '%s' "$key_value" | tr -d '[:space:]')"
key_state=""
if [ -z "$key_value" ]; then
  if grep -q '^[[:space:]]*HINDSIGHT_API_LLM_API_KEY=' "$HS_ENV"; then
    key_state="empty"
  else
    key_state="missing"
  fi
elif [ "$key_value" = "your-key" ]; then
  key_state="placeholder"
fi
if [ -n "$key_state" ]; then
  case "$key_state" in
    missing)     why="${HS_ENV#$ROOT/} has no HINDSIGHT_API_LLM_API_KEY line at all." ;;
    empty)       why="HINDSIGHT_API_LLM_API_KEY in ${HS_ENV#$ROOT/} is empty." ;;
    placeholder) why="HINDSIGHT_API_LLM_API_KEY in ${HS_ENV#$ROOT/} is still the placeholder your-key." ;;
  esac
  cat >&2 <<MSG

The memory service needs a Gemini key before it can run, and this script will not ask for one at a
prompt. $why
Get one at aistudio.google.com -> Get API key, then add this line to ${HS_ENV#$ROOT/}:

    HINDSIGHT_API_LLM_API_KEY=<your key>

If the file already has that line, replace what is after the equals sign. The app's own key goes in
.env the same way. Then run this script again. Nothing else is missing.
MSG
  exit 1
fi
ok "a key is set in ${HS_ENV#$ROOT/}"

# .env.example ships an empty HINDSIGHT_API_LLM_API_KEY line, and the memory service reads .env from
# the repository root as well, where that empty value wins over the exported one: it then dies with
# "ValueError: LLM API key is required" even though .hindsight.env holds a good key.
env_key="$(grep '^[[:space:]]*HINDSIGHT_API_LLM_API_KEY=' "$ROOT/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '[:space:]"'"'"'')"
if [ -z "$env_key" ] || [ "$env_key" = "your-key" ]; then
  tmp_env="$(mktemp)"
  if awk -v key="$key_value" '
      /^[[:space:]]*HINDSIGHT_API_LLM_API_KEY=/ { print "HINDSIGHT_API_LLM_API_KEY=" key; found = 1; next }
      { print }
      END { exit found ? 0 : 3 }
    ' "$ROOT/.env" > "$tmp_env" && [ -s "$tmp_env" ]; then
    cat "$tmp_env" > "$ROOT/.env"
    ok "filled the empty HINDSIGHT_API_LLM_API_KEY in .env as well, so it cannot shadow .hindsight.env"
  fi
  rm -f "$tmp_env"
elif [ "$env_key" != "$key_value" ]; then
  note "note: .env holds a different HINDSIGHT_API_LLM_API_KEY; the memory service reads .env, so that one wins"
fi

# A rejected key does not fail loudly on its own: the service starts, logs "Failed to verify
# GEMINI connection: 401 Unauthorized", and every model call after that fails. Check it here.
if command -v python3 >/dev/null 2>&1; then
  if python3 "$ROOT/scripts/hindsight_env.py" --check --env "$ROOT/.env" --out "$HS_ENV" > /tmp/delphic-keycheck.log 2>&1; then
    ok "the memory key is accepted by Google"
  else
    cat /tmp/delphic-keycheck.log >&2
    printf '\nCANNOT START: the memory service would start with a key Google rejects, and every call it\n' >&2
    printf 'makes would fail. Fix the line named above, then run this again.\n' >&2
    exit 1
  fi
else
  note "no python3 here to verify the key with, so the check is skipped"
fi

# The app's own key gets the same treatment: one real generateContent call, so a key the Gemini API
# refuses is named here instead of arriving as a 503 in a room later.
if command -v python3 >/dev/null 2>&1; then
  if python3 "$ROOT/scripts/hindsight_env.py" --probe-native --env "$ROOT/.env" > /tmp/delphic-appkey.log 2>&1; then
    ok "$(grep -E 'generateContent as' /tmp/delphic-appkey.log | sed 's/^ *//')"
  else
    cat /tmp/delphic-appkey.log >&2
    printf '\nCANNOT START: the app would start with a key the Gemini API rejects, so every answer\n' >&2
    printf 'would come back as a 503. Fix the line named above, then run this again.\n' >&2
    exit 1
  fi
else
  note "no python3 here to probe the app's key with, so the probe is skipped"
fi

# ------------------------------------------------- 3. the memory service install
step "3/7 the memory service (Hindsight 1.3.2, embedded Postgres)"
if [ -x "$HS_BIN" ] && "$HS_BIN" --help >/dev/null 2>&1; then
  ok "already installed and importable at ${HS_BIN#$ROOT/}"
else
  if [ -x "$HS_BIN" ]; then
    note "the binary exists but does not run (an interrupted install leaves it like that): repairing"
  fi
  [ -x "$HS_PY" ] || { note "uv venv --python 3.13 .hindsight-venv"; uv venv --python 3.13 "$HS_VENV"; }
  note "uv pip install $HINDSIGHT_PKG"
  note "(downloads a few hundred MB the first time; a minute or two)"
  uv pip install --python "$HS_PY" "$HINDSIGHT_PKG"
  "$HS_BIN" --help >/dev/null 2>&1 \
    || die "the memory service still does not run after installing. Re-run this script; if it repeats, delete .hindsight-venv and run it again."
  ok "installed at ${HS_BIN#$ROOT/}"
fi

# --------------------------------------------- 4. the memory service, up and healthy
step "4/7 starting the memory service on $HINDSIGHT_URL"
if curl -sf -m 2 -o /dev/null "$HINDSIGHT_URL/health"; then
  ok "already running and healthy, leaving it alone"
else
  ( set -a; . "$HS_ENV"; set +a; exec "$HS_BIN" ) > /tmp/delphic-hindsight.log 2>&1 &
  HS_PID=$!
  note "started pid $HS_PID, log /tmp/delphic-hindsight.log (first start runs migrations, ~25s)"
  waited=0
  code="000"
  while : ; do
    # curl prints 000 itself when it cannot connect; the || true keeps set -e quiet
    code="$(curl -s -o /tmp/delphic-hindsight-health.json -w '%{http_code}' -m 2 "$HINDSIGHT_URL/health" 2>/dev/null || true)"
    [ -n "$code" ] || code="000"
    [ "$code" != "000" ] && break
    sleep 2
    waited=$((waited + 2))
    if ! kill -0 "$HS_PID" 2>/dev/null; then
      printf 'the memory service exited during startup. Last lines of its log:\n' >&2
      tail -n 15 /tmp/delphic-hindsight.log >&2 || true
      exit 1
    fi
    if [ "$waited" -ge 180 ]; then
      if grep -qi "Failed to verify\|401 Unauthorized" /tmp/delphic-hindsight.log 2>/dev/null; then
        printf '\nThe memory service is running but never answered /health, and its log says its model key\n' >&2
        printf 'was rejected (401). Chunks-mode ingestion and lexical retrieval do not need the model, but\n' >&2
        printf 'ingestion goes through this service, so fix the key and run this again.\n' >&2
      else
        printf 'the memory service did not answer /health within 180s. Last lines of its log:\n' >&2
      fi
      tail -n 15 /tmp/delphic-hindsight.log >&2 || true
      exit 1
    fi
  done
  if [ "$code" = "200" ]; then
    ok "healthy after ${waited}s (pid $HS_PID)"
    # recall quality depends on this: without the embedding model Hindsight matches on words only
    if grep -q "ONNX provider initialized" /tmp/delphic-hindsight.log 2>/dev/null; then
      ok "Hindsight embeddings are on (semantic recall)"
    else
      note "Hindsight has not reported its embedding model yet: recall will be lexical until it does."
      note "Look for 'ONNX provider initialized' in /tmp/delphic-hindsight.log."
    fi
  else
    ok "answering after ${waited}s (pid $HS_PID), /health returned $code"
    if grep -qi "Failed to verify\|401 Unauthorized" /tmp/delphic-hindsight.log 2>/dev/null; then
      note "its model key was rejected (401). Chunks-mode ingestion and lexical retrieval do not need"
      note "the model, so ingestion and recall work; answers that need the model will not."
    fi
  fi
fi

# ------------------------------------------------------------- 5. the app's own venv
step "5/7 the app's Python environment"
if [ -x "$APP_PY" ] && "$APP_PY" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1; then
  ok "already installed at ${APP_VENV#$ROOT/}/$VENV_BIN"
else
  if [ -x "$APP_PY" ]; then
    note "the environment exists but cannot import the app's dependencies: installing into it"
  else
    note "uv venv --python 3.12 .venv"
    uv venv --python 3.12 "$APP_VENV"
  fi
  note "uv pip install -r requirements.txt"
  uv pip install --python "$APP_PY" -r requirements.txt
  "$APP_PY" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1 \
    || die "the app's environment still cannot import fastapi, pydantic and uvicorn. Delete .venv and run this again."
  ok "installed"
fi
[ -f "$ROOT/frontend/dist/index.html" ] || die "frontend/dist is missing from this checkout. It is committed: re-clone, or run: cd frontend && npm install && npm run build"

# ------------------------------------------------- 6. retain the cases into the bank
step "6/7 retaining the curated cases into Hindsight (chunks mode: no extraction calls)"
export MEMORY_BACKEND=hindsight
export HINDSIGHT_BASE_URL="$HINDSIGHT_URL"
pass=1
while : ; do
  note "pass $pass, up to ${INGEST_MINUTES} minutes"
  set +e
  "$APP_PY" scripts/ingest_memory.py --minutes "$INGEST_MINUTES"
  rc=$?
  set -e
  [ "$rc" -eq 0 ] && break
  if [ "$rc" -eq 3 ] && [ "$pass" -lt 5 ]; then
    pass=$((pass + 1))
    continue
  fi
  [ "$rc" -eq 3 ] && die "the case bank is still incomplete after 5 passes. Re-run this script to continue: ingestion resumes, it does not repeat."
  die "ingestion failed (exit $rc). The lines above say which case and why."
done
status_line="$("$APP_PY" scripts/ingest_memory.py --status 2>/dev/null | head -1 || true)"
ok "${status_line:-ingest finished}"

# ------------------------------------------------------- 7. the app, against Hindsight
step "7/7 starting the app on $APP_URL"
. "$ROOT/scripts/port_guard.sh"
GUARD_HINT="REPLACE=1 ./scripts/demo_real.sh" port_guard "$PORT" "the app" || exit 1
MEMORY_BACKEND=hindsight HINDSIGHT_BASE_URL="$HINDSIGHT_URL" \
  "$APP_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --app-dir backend \
  > /tmp/delphic-app.log 2>&1 &
APP_PID=$!
note "pid $APP_PID, log /tmp/delphic-app.log"
waited=0
until curl -sf -m 2 -o /dev/null "$APP_URL/api/health"; do
  # the app answering is not proof that THIS app is answering: if the process we started is gone, the
  # port was held by something older and the loop would have been satisfied by it
  if ! kill -0 "$APP_PID" 2>/dev/null; then
    printf 'the app exited immediately. Last lines of its log:\n' >&2
    tail -n 15 /tmp/delphic-app.log >&2 || true
    exit 1
  fi
  sleep 0.5
  waited=$((waited + 1))
  if [ "$waited" -ge 120 ]; then
    printf 'the app did not answer /api/health within 60s. Last lines of its log:\n' >&2
    tail -n 15 /tmp/delphic-app.log >&2 || true
    exit 1
  fi
done

# the one line that matters: what /api/health says the memory actually is
"$APP_PY" - "$APP_URL/api/health" <<'PY'
import json, sys, urllib.request
try:
    d = json.loads(urllib.request.urlopen(sys.argv[1], timeout=10).read().decode())
except Exception as exc:
    print(f"   memory: could not read /api/health ({exc})")
    raise SystemExit(1)
m = d.get("memory", {})
backend, reachable, note = m.get("backend"), m.get("reachable"), (m.get("note") or "").strip()
print(f"   memory: backend={backend} reachable={reachable} cases_in_app={d.get('cases')} memories_recorded={d.get('memory_events')}")
if backend == "hindsight" and reachable:
    print("   ok   memory is really Hindsight, not the development adapter")
elif backend == "hindsight":
    print(f"   !!   Hindsight is the configured backend but it is not reachable: {note}")
    raise SystemExit(2)
else:
    print(f"   !!   memory is NOT Hindsight, it is the {backend} adapter: {note}")
    raise SystemExit(2)
PY
memory_rc=$?

echo
echo "Delphic is up:  $APP_URL"
echo "Persistent memory: $HINDSIGHT_URL   (Hindsight, embedded Postgres, the 70 curated cases)"
echo "Press Ctrl-C to stop."
if [ -n "$HS_PID" ]; then
  echo "This script started the memory service (pid $HS_PID); Ctrl-C stops it too. Data stays in its"
  echo "embedded Postgres, so the next run picks up where this one stopped instead of re-ingesting."
else
  echo "The memory service was already running, so it is left running when this stops."
fi

[ "$memory_rc" -eq 0 ] || printf '\nThe stack is up but memory is degraded (see the memory line above).\n' >&2
wait "$APP_PID"
