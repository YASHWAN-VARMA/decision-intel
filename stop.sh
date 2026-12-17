#!/usr/bin/env bash
# Stop everything ./start.sh started, and anything else holding the two ports.
#
#   ./stop.sh
#
# It stops the processes by the pids start.sh recorded, then sweeps the app port and the memory port,
# then says whether both are free. Nothing is left behind: no pid files, no listening sockets.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_PORT="${APP_PORT:-8010}"
HS_PORT="${HS_PORT:-8888}"
RUN="$ROOT/.run"

say() { printf '%s\n' "$*"; }
port_pids() { lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null || true; }

stopped_any=0

for name in backend hindsight; do
  pidfile="$RUN/$name.pid"
  [ -f "$pidfile" ] || continue
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
    say "stopping $name (pid $pid)"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 5); do
      sleep 1
      kill -0 "$pid" 2>/dev/null || break
    done
    if kill -0 "$pid" 2>/dev/null; then
      say "  $name did not stop in 5s, killing it"
      kill -9 "$pid" 2>/dev/null || true
    fi
    stopped_any=1
  fi
  rm -f "$pidfile"
done

# the ingest helper runs beside the app and holds the same interpreter
pkill -f "scripts/ingest_memory.py" 2>/dev/null && { say "stopped the case ingest helper"; stopped_any=1; }

# whatever else is on the ports, whoever started it
for port in "$APP_PORT" "$HS_PORT"; do
  pids="$(port_pids "$port")"
  if [ -n "$pids" ]; then
    say "port $port still held by $pids: stopping"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    sleep 2
    pids="$(port_pids "$port")"
    if [ -n "$pids" ]; then
      # shellcheck disable=SC2086
      kill -9 $pids 2>/dev/null || true
      sleep 1
    fi
    stopped_any=1
  fi
done

sleep 1
left_app="$(port_pids "$APP_PORT")"
left_hs="$(port_pids "$HS_PORT")"
if [ -z "$left_app" ] && [ -z "$left_hs" ]; then
  say "ports $APP_PORT and $HS_PORT are free"
else
  say "WARNING: something still holds them: app port ${left_app:-none}, memory port ${left_hs:-none}"
  say "run: lsof -i tcp:$APP_PORT -i tcp:$HS_PORT"
fi

rm -f "$RUN/url"
[ "$stopped_any" = "1" ] || say "nothing was running"
say "stopped."
