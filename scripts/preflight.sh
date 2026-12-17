#!/usr/bin/env bash
# Preflight: one command that says whether the demo will work.
#
#   ./scripts/preflight.sh
#
# It stops stale processes from earlier runs (a leftover uvicorn holding a few
# hundred MB is enough to make Hindsight hang at model load), starts Hindsight,
# waits for its /health, starts the backend, waits for /api/health, then runs one
# real analysis end to end and prints the status of every pipeline stage.
#
# Exit codes: 0 everything ready. 1 a step failed (the message names it).
# 2 the stack is up but the warm-up analysis came back degraded.
#
# Overrides, all optional:
#   API_PORT=8010  HINDSIGHT_PORT=8888  HINDSIGHT_TIMEOUT=150  API_TIMEOUT=60
#   HINDSIGHT_BIN=/path/to/hindsight-api   HINDSIGHT_ENV=/path/to/.hindsight.env
#   APP_ENV=/path/to/.env   LOG_DIR=/tmp
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_PORT="${API_PORT:-8010}"
HINDSIGHT_PORT="${HINDSIGHT_PORT:-8888}"
# A virtualenv uses bin/ on macOS and Linux and Scripts/ on Windows (Git Bash, Msys, Cygwin).
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) VENV_BIN="Scripts"; PY_NAME="python.exe" ;;
  *)                               VENV_BIN="bin";     PY_NAME="python" ;;
esac
HINDSIGHT_BIN="${HINDSIGHT_BIN:-$ROOT/.hindsight-venv/$VENV_BIN/hindsight-api}"
HINDSIGHT_ENV="${HINDSIGHT_ENV:-$ROOT/.hindsight.env}"
APP_ENV="${APP_ENV:-$ROOT/.env}"
HINDSIGHT_TIMEOUT="${HINDSIGHT_TIMEOUT:-150}"
API_TIMEOUT="${API_TIMEOUT:-60}"
LOG_DIR="${LOG_DIR:-/tmp}"
PY="$ROOT/.venv/$VENV_BIN/$PY_NAME"

HINDSIGHT_URL="http://127.0.0.1:$HINDSIGHT_PORT"
API_URL="http://127.0.0.1:$API_PORT"

step() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok   %s\n' "$*"; }
warn() { printf '   warn %s\n' "$*"; }
fail() { printf '\nPREFLIGHT FAILED: %s\n' "$*" >&2; exit 1; }

port_busy() { # port
  "$PY" - "$1" <<'PYEOF'
import socket, sys
sock = socket.socket()
sock.settimeout(1)
sys.exit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PYEOF
}

wait_for() { # url seconds label logfile
  local url="$1" limit="$2" label="$3" log="$4" waited=0
  until curl -sf -m 2 -o /dev/null "$url"; do
    sleep 2
    waited=$((waited + 2))
    if [ "$waited" -ge "$limit" ]; then
      printf '\nPREFLIGHT FAILED: %s did not answer %s within %ss.\nLast lines of %s:\n' \
        "$label" "$url" "$limit" "$log" >&2
      tail -n 12 "$log" >&2 || true
      exit 1
    fi
  done
  ok "$label answered after ${waited}s"
}

step "1/5 stopping stale processes from earlier runs"
stopped=0
for pattern in 'uvicorn app.main:app' 'hindsight-api'; do
  if pgrep -f "$pattern" >/dev/null 2>&1; then
    pkill -f "$pattern" >/dev/null 2>&1 && stopped=$((stopped + 1))
  fi
done
sleep 2
for pattern in 'uvicorn app.main:app' 'hindsight-api'; do
  pgrep -f "$pattern" >/dev/null 2>&1 && pkill -9 -f "$pattern" >/dev/null 2>&1
done
sleep 1
ok "cleared $stopped running process group(s)"

step "2/5 checking the install"
[ -x "$HINDSIGHT_BIN" ] || fail "no Hindsight binary at $HINDSIGHT_BIN. Install it as step 1 of the README."
[ -x "$PY" ] || fail "no Python at $PY. Create the backend venv as step 2 of the README."
[ -f "$APP_ENV" ] || fail "no $APP_ENV. Copy the README's step-2 block into it and put the Gemini key in."
[ -f "$HINDSIGHT_ENV" ] || fail "no $HINDSIGHT_ENV. Copy the README's step-1 block into it and put the Gemini key in."
grep -q 'your-key' "$APP_ENV" 2>/dev/null && warn "$APP_ENV still contains the placeholder your-key"
grep -q 'your-key' "$HINDSIGHT_ENV" 2>/dev/null && warn "$HINDSIGHT_ENV still contains the placeholder your-key"
[ -f "$ROOT/frontend/dist/index.html" ] || warn "frontend/dist is missing: the API will 404 until you run npm run build in frontend/"
ok "files in place"

port_busy "$HINDSIGHT_PORT" && fail "port $HINDSIGHT_PORT is already held by another program. Stop it, or run with HINDSIGHT_PORT=<free port> and set HINDSIGHT_BASE_URL to match."

step "3/5 starting Hindsight on $HINDSIGHT_URL"
(
  cd "$ROOT" || exit 1
  set -a
  # shellcheck disable=SC1090
  . "$HINDSIGHT_ENV"
  set +a
  setsid nohup "$HINDSIGHT_BIN" > "$LOG_DIR/praxis-hindsight.log" 2>&1 < /dev/null &
)
wait_for "$HINDSIGHT_URL/health" "$HINDSIGHT_TIMEOUT" "Hindsight" "$LOG_DIR/praxis-hindsight.log"

port_busy "$API_PORT" && fail "port $API_PORT is already held by another program. Stop it, or run with API_PORT=<free port>."

step "4/5 starting the backend on $API_URL"
(
  cd "$ROOT" || exit 1
  setsid nohup "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" --app-dir backend \
    > "$LOG_DIR/praxis-api.log" 2>&1 < /dev/null &
)
wait_for "$API_URL/api/health" "$API_TIMEOUT" "backend" "$LOG_DIR/praxis-api.log"

health="$("$PY" - "$API_URL/api/health" <<'PY'
import json, sys, urllib.request
print(urllib.request.urlopen(sys.argv[1], timeout=10).read().decode())
PY
)" || fail "could not read /api/health"

memory="$("$PY" -c 'import json,sys; d=json.loads(sys.argv[1]); print(d["memory"]["backend"], d["memory"].get("reachable"))' "$health")"
model="$("$PY" -c 'import json,sys; d=json.loads(sys.argv[1]); print(d["llm"]["model"] or "unresolved")' "$health")"
cases="$("$PY" -c 'import json,sys; print(json.loads(sys.argv[1])["cases"])' "$health")"
echo "   memory: $memory · model: $model · cases: $cases"
case "$memory" in
  hindsight*) ok "memory is Hindsight" ;;
  *) fail "memory backend is '$memory', not hindsight. The demo's spine is missing: check HINDSIGHT_BASE_URL in $APP_ENV and the Hindsight log." ;;
esac

step "5/5 warm-up analysis (one real run, all stages)"
"$PY" "$ROOT/scripts/preflight_warmup.py" "$API_URL"
warm_status=$?

printf '\n== summary\n'
if [ "$warm_status" -eq 1 ]; then
  fail "the warm-up analysis did not complete. See $LOG_DIR/praxis-api.log."
fi
if [ "$warm_status" -eq 2 ]; then
  printf '   The stack is up, but the warm-up analysis has a degraded stage (see the marks above).\n'
  printf '   A degraded stage means that part of the demo will be thin: usually the model is rate-limiting\n'
  printf '   or slow. Wait a minute and run preflight again.\n'
  exit 2
fi
printf '   Ready. Hindsight %s, backend %s, one analysis through every stage.\n' "$HINDSIGHT_URL" "$API_URL"
printf '   Open %s for the app, or ?demo=1 for a scripted run.\n' "$API_URL"
exit 0
