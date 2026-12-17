#!/usr/bin/env bash
# One short word to start the Band agent:  bash band.sh
#
# It exists because the full command is long enough to lose a space or pick up an invisible
# character on the way in. This resolves uv, drops any stale virtualenv that would hijack it,
# and runs band_agent.py from the repository root no matter where you called it from.
set -uo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

UV="$(command -v uv 2>/dev/null || true)"
[ -n "$UV" ] || UV="$HOME/.local/bin/uv"
if [ ! -x "$UV" ]; then
  echo "uv not found, install it from astral.sh:" >&2
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
  exit 1
fi

# A stale .venv-demo activated in the shell points uv at a python that may be broken
unset VIRTUAL_ENV

show_shape() {
  cat >&2 <<'YAML'
agent_config.yaml in this folder needs the agent name, then the two fields indented under it:

  delphic_memory:
    agent_id: "<ID>"
    api_key: "<API Key>"

Copy agent_config.example.yaml to agent_config.yaml and fill in the two values. Both come from
app.band.ai -> Agents -> Delphic Memory -> Connect remote agent. The file is gitignored.
YAML
}

if [ ! -f agent_config.yaml ]; then
  echo "no agent_config.yaml in $(pwd)" >&2
  show_shape
  exit 1
fi
if ! grep -qE '^[[:space:]]*agent_id:[[:space:]]*[^[:space:]]' agent_config.yaml \
   || ! grep -qE '^[[:space:]]*api_key:[[:space:]]*[^[:space:]]' agent_config.yaml; then
  echo "agent_config.yaml is missing agent_id or api_key (or the value is empty)" >&2
  show_shape
  exit 1
fi

exec "$UV" run --with-requirements requirements-band.txt python band_agent.py "$@"
