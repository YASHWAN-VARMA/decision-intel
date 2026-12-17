#!/usr/bin/env bash
# One command, no keys, no signup: boots Delphic on a recorded two-version analysis,
# with the memory panel already holding notes.
#
#   ./scripts/demo.sh            # install if needed, seed, serve on http://127.0.0.1:8010
#   PORT=9000 ./scripts/demo.sh  # another port
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8010}"

# A virtualenv puts its executables in bin/ on macOS and Linux, and in Scripts/ on Windows (including
# Git Bash, Msys and Cygwin). Resolve it once, so the script runs on the machine the reviewer has.
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) VENV_BIN="$ROOT/.venv-demo/Scripts" ;;
  *)                               VENV_BIN="$ROOT/.venv-demo/bin" ;;
esac
PY="$VENV_BIN/python"

cd "$ROOT"

# Readiness is a dependency probe, not the presence of a directory: a failed earlier run leaves a
# half-built .venv-demo that imports nothing, and skipping the install then fails inside the app.
NEEDS_INSTALL=1
if [ -x "$PY" ] && "$PY" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1; then
  NEEDS_INSTALL=0
fi

if [ "$NEEDS_INSTALL" = "1" ]; then
  if [ -x "$PY" ]; then
    echo "== the environment at $VENV_BIN is incomplete; installing into it"
  else
    echo "== creating a virtual environment in .venv-demo"
    echo "   python3 -m venv .venv-demo"
    python3 -m venv .venv-demo
    "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
  fi
  # python -m pip, not the pip shim: a shim can be missing even when the interpreter works
  echo "   $PY -m pip install --upgrade pip"
  "$PY" -m pip install --quiet --upgrade pip
  echo "   $PY -m pip install -r requirements.txt"
  "$PY" -m pip install --quiet -r requirements.txt
  if ! "$PY" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1; then
    echo "the install did not produce a working environment. Delete .venv-demo and run this again," >&2
    echo "or install the three packages by hand into $VENV_BIN." >&2
    exit 1
  fi
  echo "== dependencies installed"
else
  echo "== dependencies already present in $VENV_BIN"
fi

if [ ! -f frontend/dist/index.html ]; then
  echo "frontend/dist is missing from this checkout. It is committed; re-clone or run:"
  echo "  cd frontend && npm install && npm run build"
  exit 1
fi

# the recorded run is real output from an earlier live run of this pipeline
echo "== seeding the recorded run"
# seed_demo prints a hint with its own default port; the script prints the real URL below
MEMORY_BACKEND=dev "$PY" scripts/seed_demo.py | grep -v "^open http" | tee /tmp/praxis-seed.txt

SCENARIO="$(grep -oE 'sc-[a-z0-9]+' /tmp/praxis-seed.txt | head -1)"

echo "== starting Delphic on http://127.0.0.1:$PORT"
MEMORY_BACKEND=dev "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --app-dir backend &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT

for _ in $(seq 1 40); do
  curl -sf -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null && break
  sleep 0.5
done

# two notes, so "what I remember" is populated without any key
"$PY" - "$PORT" <<'PYNOTES'
import json, sys, urllib.request
port = sys.argv[1]
notes = [
    ("The state budget ceiling for this reform is 4,200 crore rupees and the finance department will not move it.", "s-demo1"),
    ("The minister wants a decision before the monsoon session, so anything needing legislation is out of scope this year.", "s-demo1"),
]
for text, session in notes:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/memory/note",
                                 data=json.dumps({"text": text, "session_id": session}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print(f"   remembered: {text[:60]}...")
    except Exception as exc:
        print(f"   note not stored (the panel still works): {exc}")
PYNOTES

echo
echo "Delphic is up:  http://127.0.0.1:$PORT/?scenario=$SCENARIO"
echo "Recorded run: the four analysis panels. Memory panel: type a fact and press Remember this."
echo "Press Ctrl-C to stop."
wait $SERVER
