#!/usr/bin/env bash
# Refuse to start a server on a port that is already answering, instead of starting one that dies
# while the old process keeps serving.
#
# This exists because it happened: a uvicorn from before a `git pull` still held 8010, a new one
# failed to bind, and the start script reported success because /api/health answered - from the old
# process. An hour went into reading new code's symptoms against old code.
#
#   . scripts/port_guard.sh
#   port_guard 8010 "the app"        # exits 1 with the holder named, unless REPLACE=1
#
# REPLACE=1 kills the holder and says so, which is what a demo machine usually wants.

port_holder() {
  local port="$1" pid=""
  if command -v lsof >/dev/null 2>&1; then
    pid="$(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null | head -1)"
  fi
  if [ -z "$pid" ] && command -v ss >/dev/null 2>&1; then
    pid="$(ss -ltnp 2>/dev/null | awk -v p=":$port" '$4 ~ p {print $NF}' | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1)"
  fi
  if [ -z "$pid" ] && command -v fuser >/dev/null 2>&1; then
    pid="$(fuser -n tcp "$port" 2>/dev/null | tr -s ' ' '\n' | grep -E '^[0-9]+$' | head -1)"
  fi
  printf '%s' "$pid"
}

port_guard() {
  local port="$1" what="${2:-something}" pid started
  pid="$(port_holder "$port")"
  if [ -z "$pid" ] && ! curl -sf -m 1 -o /dev/null "http://127.0.0.1:$port/api/health"; then
    return 0
  fi
  started=""
  if [ -n "$pid" ] && command -v ps >/dev/null 2>&1; then
    started="$(ps -o lstart= -p "$pid" 2>/dev/null | sed 's/^ *//')"
  fi
  if [ "${REPLACE:-0}" = "1" ] && [ -n "$pid" ]; then
    printf '   note   port %s was already held by pid %s%s - stopping it (REPLACE=1)\n' \
      "$port" "$pid" "${started:+ (started $started)}"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      sleep 0.5
      curl -sf -m 1 -o /dev/null "http://127.0.0.1:$port/api/health" || return 0
    done
    printf 'CANNOT START: pid %s still holds port %s after SIGTERM. Stop it with: kill -9 %s\n' \
      "$pid" "$port" "$pid" >&2
    return 1
  fi
  holder=""
  if [ -n "$pid" ]; then
    holder=" by pid $pid"
    [ -n "$started" ] && holder="$holder (started $started)"
  fi
  {
    printf '\nCANNOT START: port %s is already in use%s, so %s cannot start.\n' \
      "$port" "$holder" "$what"
    printf 'A second start would look successful while the old process kept answering, which is how\n'
    printf 'old code ends up being tested by mistake.\n\n'
    [ -n "$pid" ] && printf 'Stop it and start again:   kill %s\n' "$pid"
    printf 'Or let this script do it:  %s\n' "${GUARD_HINT:-REPLACE=1 <same command>}"
  } >&2
  return 1
}
