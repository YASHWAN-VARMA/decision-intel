#!/usr/bin/env bash
# Start only the backend, on port 8010 by default:  bash backend.sh
#
# The Band agent calls this over HTTP, so restarting it here is enough; the agent does not need a
# restart. If the model key is missing, the backend refuses to start and prints the exact line to
# add to .env rather than answering 503 in a room later.
set -uo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

UV="$(command -v uv 2>/dev/null || true)"
[ -n "$UV" ] || UV="$HOME/.local/bin/uv"

case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) VENV_BIN="Scripts"; PY_NAME="python.exe" ;;
  *)                               VENV_BIN="bin";     PY_NAME="python" ;;
esac
APP_PY=".venv/$VENV_BIN/$PY_NAME"
PORT="${PORT:-8010}"

# a stale .venv-demo in the shell must not decide which python runs
unset VIRTUAL_ENV

if [ ! -x "$APP_PY" ] || ! "$APP_PY" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1; then
  [ -x "$UV" ] || { echo "uv not found, install it from astral.sh:" >&2; echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2; exit 1; }
  echo "== installing the backend's Python environment"
  [ -x "$APP_PY" ] || "$UV" venv --python 3.12 .venv
  "$UV" pip install --python "$APP_PY" -r requirements.txt
fi

# a port already answering means a second start would look successful while the old process kept
# serving old code, so this refuses instead
. "$(dirname "${BASH_SOURCE[0]}")/scripts/port_guard.sh"
GUARD_HINT="REPLACE=1 bash backend.sh" port_guard "$PORT" "the backend" || exit 1

echo "== starting the backend on http://127.0.0.1:$PORT"
exec "$APP_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --app-dir backend
