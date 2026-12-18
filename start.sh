#!/usr/bin/env bash
# Start Delphic on this machine, from a cold state, with one command.
#
#   ./start.sh          # Hindsight + the app, then open the browser
#   APP_PORT=9000 ./start.sh
#
# What it does, in order, and it stops at the first thing that fails and tells you which step that was:
#   1. checks the tools it needs
#   2. clears anything stale off the app port and the memory port
#   3. makes sure the two environments exist (first run installs them; it says so, it is not silent)
#   4. builds the frontend once if it is missing or older than the source
#   5. starts Hindsight and waits for its health endpoint, with a timeout
#   6. starts the app and waits until /api/health says memory is reachable, with a timeout
#   7. prints the URL and the health line, then opens the browser
#
# Logs are fixed files under .run/ so the terminal stays readable:
#   .run/hindsight.log   .run/backend.log   .run/start.log
# Stop everything with ./stop.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_PORT="${APP_PORT:-8010}"
HS_PORT="${HS_PORT:-8888}"
APP_URL="http://127.0.0.1:$APP_PORT"
HS_URL="http://127.0.0.1:$HS_PORT"
RUN="$ROOT/.run"
LOG="$RUN/start.log"
HS_LOG="$RUN/hindsight.log"
BE_LOG="$RUN/backend.log"
HS_WAIT="${HS_WAIT:-420}"
BE_WAIT="${BE_WAIT:-180}"
INGEST_MINUTES="${INGEST_MINUTES:-6}"

# ./start.sh --fresh-demo hands over to the reset, which starts the app itself if it has to.
if [ "${1:-}" = "--fresh-demo" ]; then
  exec "$ROOT/fresh-demo.sh" "${@:2}"
fi

mkdir -p "$RUN"
: > "$LOG"
STEP=""

say()  { printf '%s\n' "$*" | tee -a "$LOG"; }
step() { STEP="$*"; printf '\n== %s\n' "$*" | tee -a "$LOG"; }
ok()   { printf '   ok   %s\n' "$*" | tee -a "$LOG"; }

die() {
  printf '\nFAILED at step: %s\n' "$STEP" | tee -a "$LOG" >&2
  printf 'what to look at: %s\n' "$*" | tee -a "$LOG" >&2
  printf 'logs: %s  %s  %s\n' "${HS_LOG#$ROOT/}" "${BE_LOG#$ROOT/}" "${LOG#$ROOT/}" | tee -a "$LOG" >&2
  exit 1
}

port_pids() { lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null || true; }

free_port() {  # free_port <port> <what>
  local port="$1" what="$2" pids
  pids="$(port_pids "$port")"
  if [ -z "$pids" ]; then
    ok "port $port is free ($what)"
    return 0
  fi
  say "   port $port is held by pid(s) $pids ($what): stopping them"
  # shellcheck disable=SC2086
  kill $pids 2>/dev/null || true
  for _ in $(seq 1 10); do
    sleep 1
    [ -z "$(port_pids "$port")" ] && { ok "port $port freed"; return 0; }
  done
  pids="$(port_pids "$port")"
  say "   still held by $pids after 10s: killing hard"
  # shellcheck disable=SC2086
  kill -9 $pids 2>/dev/null || true
  sleep 1
  [ -z "$(port_pids "$port")" ] || die "port $port is still held by $(port_pids "$port") after kill -9. Reboot the terminal session or run: kill -9 $(port_pids "$port")"
  ok "port $port freed"
}

# ---------------------------------------------------------------- 1. tools
step "1/7 the tools this needs"
for t in python3 curl lsof; do
  command -v "$t" >/dev/null 2>&1 || die "$t is not installed or not on PATH. On macOS: brew install $t"
done
ok "python3 $(python3 --version 2>&1 | awk '{print $2}'), curl, lsof"
[ -f "$ROOT/.env.example" ] || die "this is not the repository root: .env.example is missing"
ok "repository at $ROOT"

# ---------------------------------------------------------------- 2. stale processes
step "2/7 clearing anything stale off ports $APP_PORT and $HS_PORT"
# A previous run that was killed leaves a uvicorn holding the app port and a Hindsight holding the
# memory port. Both make the next start look successful while serving old code or no memory at all.
if curl -fs -m 2 -o /dev/null "$APP_URL/api/health" 2>/dev/null; then
  health_now="$(curl -fsS -m 40 "$APP_URL/api/health" 2>/dev/null || true)"
  reachable="$(printf '%s' "$health_now" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("memory",{}).get("reachable"))' 2>/dev/null || echo unknown)"
  if [ "$reachable" = "True" ]; then
    ok "the app is already running on $APP_URL with memory reachable, leaving it alone"
    say ""
    say "URL:     $APP_URL"
    say "health:  $(printf '%s' "$health_now" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("memory", d["memory"].get("backend"), "reachable", d["memory"].get("reachable"), "probe", d["memory"].get("probe"), "commit", d.get("commit"))' 2>/dev/null || echo "$health_now")"
    say "stop:    ./stop.sh"
    exit 0
  fi
  say "   the app answers on $APP_URL but memory is not reachable ($reachable): restarting both"
fi
free_port "$APP_PORT" "app"
free_port "$HS_PORT" "memory service"

# ---------------------------------------------------------------- 3. environments
step "3/7 the two environments"
if [ ! -f "$ROOT/.env" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  ok "wrote .env from .env.example"
else
  ok ".env is there"
fi
key_state="$(python3 - "$ROOT" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
def read(path):
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            m = re.match(r'^([A-Z_]+)=(.*)$', line.strip())
            if m:
                out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out
app = read(root / ".env")
hs = read(root / ".hindsight.env")
app_key = app.get("GEMINI_API_KEY") or app.get("HINDSIGHT_API_LLM_API_KEY") or ""
hs_key = hs.get("HINDSIGHT_API_LLM_API_KEY") or app_key
print("ok" if (app_key and hs_key and hs_key != "your-key") else "missing")
PY
)"
[ "$key_state" = "ok" ] || die "no Gemini key. Put one in .env (GEMINI_API_KEY=...) and one in .hindsight.env (HINDSIGHT_API_LLM_API_KEY=...). Get one at aistudio.google.com -> Get API key."
ok "a Gemini key is present in .env and .hindsight.env"

APP_PY="$ROOT/.venv/bin/python"
HS_BIN="$ROOT/.hindsight-venv/bin/hindsight-api"

if [ -x "$APP_PY" ] && "$APP_PY" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  ok "app environment ready"
else
  say "   installing the app environment (first run only, a minute or two)"
  [ -x "$APP_PY" ] || python3 -m venv "$ROOT/.venv" >>"$LOG" 2>&1 || die "could not create .venv. Is python3 with venv available? On Debian/Ubuntu: apt install python3-venv"
  "$APP_PY" -m pip install --quiet --upgrade pip >>"$LOG" 2>&1 || true
  "$APP_PY" -m pip install --quiet -r "$ROOT/requirements.txt" >>"$LOG" 2>&1 || die "pip install failed; see .run/start.log"
  ok "app environment installed"
fi

if [ -x "$HS_BIN" ] && "$HS_BIN" --help >/dev/null 2>&1; then
  ok "memory service ready"
else
  command -v uv >/dev/null 2>&1 || die "uv is needed to install the memory service: curl -LsSf https://astral.sh/uv/install.sh | sh (then open a new terminal)"
  say "   installing the memory service (first run only; a few hundred MB, a few minutes)"
  [ -x "$ROOT/.hindsight-venv/bin/python" ] || uv venv --python 3.13 "$ROOT/.hindsight-venv" >>"$LOG" 2>&1 || die "uv venv failed; see .run/start.log"
  uv pip install --python "$ROOT/.hindsight-venv/bin/python" \
    "hindsight-api-slim[embedded-db,local-onnx]==1.3.2" >>"$LOG" 2>&1 || die "installing Hindsight failed; see .run/start.log"
  [ -x "$HS_BIN" ] || die "Hindsight installed but $HS_BIN is not executable. Delete .hindsight-venv and run ./start.sh again."
  ok "memory service installed"
fi

# ---------------------------------------------------------------- 4. frontend
step "4/7 the frontend the backend serves"
DIST="$ROOT/frontend/dist/index.html"
if [ -f "$DIST" ] && [ -z "$(find "$ROOT/frontend/src" -newer "$DIST" -print -quit 2>/dev/null)" ]; then
  ok "frontend/dist is current"
else
  command -v npm >/dev/null 2>&1 || die "the frontend needs a build and npm is not installed. Install Node 20+ (brew install node), or restore frontend/dist from git: git checkout -- frontend/dist"
  say "   building the frontend once (npm ci && npm run build)"
  ( cd "$ROOT/frontend" && { [ -d node_modules ] || npm ci; } && npm run build ) >>"$LOG" 2>&1 \
    || die "the frontend build failed; see .run/start.log"
  [ -f "$DIST" ] || die "the build finished but $DIST is still missing"
  ok "frontend built into frontend/dist"
fi

# ---------------------------------------------------------------- 5. memory service
step "5/7 starting the memory service on $HS_URL"
: > "$HS_LOG"
( cd "$ROOT" && set -a && . "$ROOT/.hindsight.env" && set +a && exec "$HS_BIN" ) >>"$HS_LOG" 2>&1 &
HS_PID=$!
printf '%s\n' "$HS_PID" > "$RUN/hindsight.pid"
hs_ok=0
for i in $(seq 1 "$HS_WAIT"); do
  if ! kill -0 "$HS_PID" 2>/dev/null; then
    printf '\n   the memory service exited after %ss. Last lines:\n' "$i" | tee -a "$LOG" >&2
    tail -20 "$HS_LOG" | tee -a "$LOG" >&2
    die "the memory service exited. The lines above say why; a rejected key shows as 401 Unauthorized"
  fi
  if curl -fs -m 2 -o /dev/null "$HS_URL/health" 2>/dev/null; then hs_ok=1; break; fi
  sleep 1
done
[ "$hs_ok" = "1" ] || { tail -20 "$HS_LOG" | tee -a "$LOG" >&2; die "the memory service did not answer $HS_URL/health within ${HS_WAIT}s. The first boot on a machine downloads its embedding model, which takes minutes; run ./start.sh again, it resumes"; }
ok "memory service healthy after ${i}s (pid $HS_PID)"

# ------------------------------------------------- a fresh store gets the recorded run
# A clone has no SQLite file (it is gitignored), so the panels would open empty. The recorded run is
# real output from an earlier live analysis, labelled as recorded in the UI, and a live run becomes a
# new version on top of it.
DB_FILE="${DB_PATH:-$ROOT/backend/data/decision_intel.db}"
scenarios="$("$APP_PY" - "$DB_FILE" <<'PYDB' 2>/dev/null || echo 0
import sqlite3, sys, pathlib
db = pathlib.Path(sys.argv[1])
if not db.exists():
    print(0)
else:
    print(sqlite3.connect("file:%s?mode=ro" % db, uri=True).execute("select count(*) from scenarios").fetchone()[0])
PYDB
)"
if [ "${scenarios:-0}" = "0" ]; then
  step "5b/7 no scenarios in the store yet: seeding the recorded demo run"
  if "$APP_PY" "$ROOT/scripts/seed_demo.py" --db "$DB_FILE" >>"$LOG" 2>&1; then
    ok "recorded demo run seeded"
  else
    say "   could not seed the recorded run (not fatal; the app still starts)"
  fi
fi

# ---------------------------------------------------------------- 6. the app
step "6/7 starting the app on $APP_URL"
: > "$BE_LOG"
( cd "$ROOT" && EMBEDDING_MODEL_DIR="${EMBEDDING_MODEL_DIR:-/nonexistent}" \
    exec "$APP_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$APP_PORT" --app-dir "$ROOT/backend" ) >>"$BE_LOG" 2>&1 &
APP_PID=$!
printf '%s\n' "$APP_PID" > "$RUN/backend.pid"

# The cases are retained beside the app, not in front of it: the analysis path ingests what it needs,
# so a first boot is usable while the 71 cases fill in.
( cd "$ROOT" && EMBEDDING_MODEL_DIR="${EMBEDDING_MODEL_DIR:-/nonexistent}" \
    exec "$APP_PY" "$ROOT/scripts/ingest_memory.py" --minutes "$INGEST_MINUTES" ) >>"$RUN/ingest.log" 2>&1 &

be_ok=0
for i in $(seq 1 "$BE_WAIT"); do
  if ! kill -0 "$APP_PID" 2>/dev/null; then
    printf '\n   the app exited after %ss. Last lines:\n' "$i" | tee -a "$LOG" >&2
    tail -20 "$BE_LOG" | tee -a "$LOG" >&2
    die "the app exited. If it says the address is in use, run ./stop.sh and try again"
  fi
  if curl -fs -m 40 -o /dev/null "$APP_URL/api/health" 2>/dev/null; then be_ok=1; break; fi
  sleep 1
done
[ "$be_ok" = "1" ] || { tail -20 "$BE_LOG" | tee -a "$LOG" >&2; die "the app did not answer $APP_URL/api/health within ${BE_WAIT}s"; }
ok "the app answers after ${i}s (pid $APP_PID)"

# memory reachable, not just "the app is up": this is the line that matters
reach_ok=0
for i in $(seq 1 60); do
  line="$(curl -fsS -m 5 "$APP_URL/api/health" 2>/dev/null || true)"
  reach="$(printf '%s' "$line" | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d.get("memory",{}).get("reachable"))' 2>/dev/null || echo unknown)"
  if [ "$reach" = "True" ]; then reach_ok=1; break; fi
  sleep 1
done
[ "$reach_ok" = "1" ] || die "the app is up but /api/health says memory is not reachable. That usually means the memory service died just after starting: see .run/hindsight.log"

# ---------------------------------------------------------------- 7. tell him
step "7/7 ready"
HEALTH_LINE="$(curl -fs -m 5 "$APP_URL/api/health" 2>/dev/null | python3 -c '
import sys, json
d = json.load(sys.stdin)
m = d.get("memory", {}) or {}
llm = d.get("llm", {}) or {}
print("memory %s | reachable %s | probe %s | model %s | cases %s | commit %s" % (
    m.get("backend"), m.get("reachable"), m.get("probe"),
    llm.get("model") or "unresolved", d.get("cases"), d.get("commit")))
' 2>/dev/null || echo "could not read /api/health")"

# open the demo scenario when the store already holds one, so the panels are not empty
SCENARIO="$(python3 - "$ROOT" <<'PY' 2>/dev/null || true
import sqlite3, sys, pathlib
db = pathlib.Path(sys.argv[1]) / "backend" / "data" / "decision_intel.db"
if db.exists():
    try:
        row = sqlite3.connect(f"file:{db}?mode=ro", uri=True).execute(
            "select s.scenario_id, count(a.analysis_id) n from scenarios s "
            "left join analyses a on a.scenario_id = s.scenario_id "
            "group by s.scenario_id order by n desc, s.rowid desc limit 1").fetchone()
        if row:
            print(row[0])
    except Exception:
        pass
PY
)"
if [ -n "${SCENARIO:-}" ]; then URL="$APP_URL/?scenario=$SCENARIO"; else URL="$APP_URL"; fi

say ""
say "Delphic is running."
say "URL:     $URL"
say "health:  $HEALTH_LINE"
say "logs:    .run/hindsight.log  .run/backend.log  .run/ingest.log"
say "stop:    ./stop.sh"
say ""
printf '%s\n' "$URL" > "$RUN/url"

if [ "$(uname -s)" = "Darwin" ]; then
  open "$URL" >/dev/null 2>&1 && say "opened in your browser"
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 && say "opened in your browser"
else
  say "open that URL yourself (no browser opener on this machine)"
fi
