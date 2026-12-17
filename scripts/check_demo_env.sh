#!/usr/bin/env bash
# Guard for the readiness rule in scripts/demo.sh.
#
# A .venv-demo that exists is not a .venv-demo that works: a run interrupted during pip leaves a
# directory that imports nothing, and treating it as ready fails later with ModuleNotFoundError
# inside the app. This check builds that broken state twice and asserts the probe demo.sh uses
# rejects both. Offline, no packages installed, a couple of seconds.
#
#   ./scripts/check_demo_env.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# the same probe scripts/demo.sh runs before deciding to skip the install
probe() { "$1" -c "import fastapi, pydantic, uvicorn" >/dev/null 2>&1; }

# 1. the directory exists but is empty, the way a run killed during venv creation leaves it
mkdir -p "$WORK/empty/.venv-demo/bin"
# 2. the directory holds a working interpreter that has none of the app's dependencies, the way a
#    run killed during pip install leaves it
python3 -m venv "$WORK/half/.venv-demo"

status=0
for case in empty half; do
  PY="$WORK/$case/.venv-demo/bin/python"
  if [ -x "$PY" ] && probe "$PY"; then
    echo "FAIL: the $case .venv-demo was treated as ready, so the install would be skipped" >&2
    status=1
  else
    echo "ok: the $case .venv-demo is not ready, so demo.sh installs into it"
  fi
done

# 3. demo.sh decides on that probe, and has no directory-existence shortcut back in
if ! grep -q 'import fastapi, pydantic, uvicorn' "$ROOT/scripts/demo.sh"; then
  echo "FAIL: scripts/demo.sh no longer probes for the dependencies" >&2
  status=1
fi
if grep -qE 'if \[ -d +\.?\.?/?\.venv-demo' "$ROOT/scripts/demo.sh"; then
  echo "FAIL: scripts/demo.sh is deciding readiness on the directory existing again" >&2
  status=1
fi

if [ "$status" = "0" ]; then
  echo "ok: demo.sh readiness is a dependency probe, not a directory check"
fi
exit "$status"
