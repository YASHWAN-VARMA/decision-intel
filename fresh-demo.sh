#!/usr/bin/env bash
# Put this machine into the exact state the demo video needs.
#
#   ./fresh-demo.sh              # start if needed, then reset memory and take a genuine cold run
#   ./start.sh --fresh-demo      # the same thing
#   ./fresh-demo.sh --force      # reset even if an analysis finished in the last two minutes
#
# What it does:
#   1. makes sure the app is up (runs ./start.sh if it is not)
#   2. refuses to touch anything if an analysis is running or just finished
#   3. empties the lesson, scenario and note banks in Hindsight, leaving the 68 curated cases
#   4. empties the app's own store of old scenarios, so the page is not full of earlier experiments
#   5. creates the cordon-charge scenario and runs the first analysis live, so version 1 is a cold run
#   6. prints the confidence it actually got, and opens the scenario
#
# It leaves one version in the evolution panel and no recorded outcome, so the next two things to do on
# camera are "Record outcome" and then "Analyse" again.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_PORT="${APP_PORT:-8010}"
HS_PORT="${HS_PORT:-8888}"
APP_URL="http://127.0.0.1:$APP_PORT"
HS_URL="http://127.0.0.1:$HS_PORT"
BANK="${HINDSIGHT_BANK_PREFIX:-decision-intel}"
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

say() { printf '%s\n' "$*"; }
die() { printf '\nCANNOT RESET: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- 1. the app
if ! curl -fs -m 30 -o /dev/null "$APP_URL/api/health" 2>/dev/null; then
  say "the app is not answering on $APP_URL, starting it first"
  "$ROOT/start.sh"
fi
curl -fs -m 30 -o /dev/null "$APP_URL/api/health" 2>/dev/null || die "the app still does not answer on $APP_URL. Run ./start.sh and read what it says."
curl -fs -m 10 -o /dev/null "$HS_URL/health" 2>/dev/null || die "the memory service is not answering on $HS_URL, so there would be nothing to reset. Run ./start.sh."

# ---------------------------------------------------------------- 2. is anything in flight
recent="$(curl -fs -m 30 "$APP_URL/api/health" >/dev/null 2>&1; "$ROOT/.venv/bin/python" - "$ROOT" <<'PY' 2>/dev/null || echo 999
import sqlite3, sys, pathlib, datetime
db = pathlib.Path(sys.argv[1]) / "backend" / "data" / "decision_intel.db"
if not db.exists():
    print(999); raise SystemExit
try:
    rows = sqlite3.connect("file:%s?mode=ro" % db, uri=True).execute("select max(created_at) from analyses").fetchone()
except Exception:
    print(999); raise SystemExit
stamp = rows[0] if rows else None
if not stamp:
    print(999); raise SystemExit
try:
    when = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
except Exception:
    print(999); raise SystemExit
now = datetime.datetime.now(datetime.timezone.utc)
print(int((now - when.astimezone(datetime.timezone.utc)).total_seconds()))
PY
)"
if [ "${recent:-999}" -lt 90 ] && [ "$FORCE" != "1" ]; then
  die "an analysis finished ${recent}s ago, so a run may still be in progress. Wait a minute, or run ./fresh-demo.sh --force"
fi

# ---------------------------------------------------------------- 3. memory banks
say ""
say "clearing the lesson, scenario and note banks (the 68 cases stay)"
for bank in lessons scenarios notes; do
  out="$(curl -fs -m 60 -X DELETE "$HS_URL/v1/default/banks/$BANK-$bank/memories" 2>&1)" \
    || die "could not clear the $bank bank: $out"
  say "   $bank: $(printf '%s' "$out" | "$ROOT/.venv/bin/python" -c 'import sys,json;d=json.load(sys.stdin);print(str(d.get("deleted_count"))+" memories cleared")' 2>/dev/null || echo "$out")"
done
cases_left="$(curl -fs -m 30 "$HS_URL/v1/default/banks/$BANK-cases/memories/list?limit=1000" 2>/dev/null \
  | "$ROOT/.venv/bin/python" -c 'import sys,json;d=json.load(sys.stdin);print(len(d.get("items") or d.get("memories") or d.get("results") or []))' 2>/dev/null || echo "?")"
say "   cases kept: $cases_left"
case "$cases_left" in
  ''|*[!0-9]*) die "could not read the cases bank, so retrieval cannot be trusted. Check the memory service, then run ./start.sh again" ;;
  0) die "the cases bank holds nothing, so a cold run would have no precedents. Re-ingest the 68 cases first: .venv/bin/python scripts/ingest_memory.py --minutes 5" ;;
esac

# ---------------------------------------------------------------- 4. old scenarios in the app's store
"$ROOT/.venv/bin/python" - "$ROOT" <<'PY' || die "could not clear the app's stored scenarios"
import sqlite3, sys, pathlib
db = pathlib.Path(sys.argv[1]) / "backend" / "data" / "decision_intel.db"
if not db.exists():
    print("   no store yet, nothing to clear")
    raise SystemExit(0)
conn = sqlite3.connect(str(db))
n = 0
for table in ("analyses", "guidance", "scenarios"):
    try:
        before = conn.total_changes
        conn.execute("delete from %s" % table)
        n += conn.total_changes - before
    except sqlite3.Error as exc:
        print("   could not clear %s: %s" % (table, exc))
conn.commit()
print("   app store cleared (%d rows)" % n)
PY

# ---------------------------------------------------------------- 5. the cold run
say ""
say "creating the cordon-charge scenario and running the first analysis (a live model call, up to a minute)"
SCENARIO_ID="$(curl -fs -m 60 -X POST "$APP_URL/api/scenarios" -H 'Content-Type: application/json' -d '{
  "title": "Cordon charge in the city centre",
  "decision": "Introduce a cordon charge on vehicles entering the city centre at peak times.",
  "context": "A mid-sized European city of 1.2 million people. Congestion is rising about 6 percent a year and air-quality limits were breached on 40 days last year. A mayoral election is 18 months away. The proposal is 8 pounds a day inside a 12 square kilometre zone, with camera enforcement and a 40 million pound annual operating cost."}' \
  | "$ROOT/.venv/bin/python" -c 'import sys,json;print(json.load(sys.stdin)["scenario_id"])' 2>/dev/null)" \
  || die "could not create the scenario"

RESP="$(mktemp)"
if ! curl -fs -m 300 -X POST "$APP_URL/api/scenarios/$SCENARIO_ID/analyse" -H 'Content-Type: application/json' -d '{}' -o "$RESP" 2>/tmp/delphic-fresh-demo.err; then
  rm -f "$RESP"
  die "the first analysis failed: $(tail -3 /tmp/delphic-fresh-demo.err | tr '\n' ' '). That is a live model call: check the key in .env, then run ./fresh-demo.sh again"
fi

"$ROOT/.venv/bin/python" - "$SCENARIO_ID" "$RESP" <<'PY' || { rm -f "$RESP"; die "the analysis came back in a shape this script does not read"; }
import json, sys
d = json.load(open(sys.argv[2]))
p = d["prediction"]
print("")
print("   version %s | confidence %d%% | baseline %d%% | %d memories cited | %d cases | guidance %d characters"
      % (d["version"], round(p["confidence"] * 100), round(p["confidence_baseline"] * 100),
         len(d.get("memory_refs") or []), len(d.get("cases") or []), len(d.get("guidance") or "")))
if not (d.get("cases") or []):
    raise SystemExit("NO_CASES")
if not (d.get("memory_refs") or []):
    print("   note: this cold run cited 0 memories. That is the true cold state on this bank: the curated\n"
          "         retriever supplies the cases, and Hindsight's contribution starts with the outcome lesson.")

open("/tmp/delphic-fresh-demo.env", "w").write("SCENARIO_ID=%s\n" % sys.argv[1])
PY
parse_status=$?
rm -f "$RESP"
if [ "$parse_status" != "0" ]; then
  die "the cold run came back with no curated cases, so the case bank is not answering. Check that the memory service is up and the 68 cases are retained (.venv/bin/python scripts/ingest_memory.py --status), then run this again"
fi

# The crossover scenario is created here but never analysed: the lesson it demonstrates only exists
# after the London outcome is recorded on camera, so it has to be analysed after that, not before.
CROSS_ID="$(curl -fs -m 60 -X POST "$APP_URL/api/scenarios" -H 'Content-Type: application/json' -d '{
  "title": "Low-emission zone in the inner ring",
  "decision": "Introduce a low-emission zone that bans pre-Euro-4 diesel vehicles from the inner ring road at all hours, with a scrappage subsidy for owners and no entry fee for compliant vehicles.",
  "context": "A second-tier Indian city of 3.4 million people where PM2.5 exceeded the national standard on 190 days last year. Around 40 percent of the inner-ring vehicle fleet is pre-Euro-4 diesel, mostly goods carriers and three-wheelers owned by small operators. The state transport department runs enforcement, the municipal corporation owns the roads, and the traders association inside the ring has opposed any restriction. The state election is 14 months away and a scrappage subsidy would need a budget line of 90 crore rupees."}' \
  | "$ROOT/.venv/bin/python" -c 'import sys,json;print(json.load(sys.stdin)["scenario_id"])' 2>/dev/null)" \
  || say "   could not create the crossover scenario (the cordon one is still ready to record)"

URL="$APP_URL/?scenario=$SCENARIO_ID"
say ""
say "Ready for the video."
say "scenario: $SCENARIO_ID"
say "URL:      $URL"
if [ -n "${CROSS_ID:-}" ]; then
  say "crossover: $CROSS_ID  (the low-emission zone, created and NOT analysed)"
  say "   open it after the London outcome is recorded and press Analyse: that is the beat where the lesson crosses over."
fi
say "one version in the evolution panel, no outcome recorded yet: record the outcome, then press Analyse again."
say ""
if [ "$(uname -s)" = "Darwin" ]; then
  open "$URL" >/dev/null 2>&1 && say "opened in your browser"
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 && say "opened in your browser"
else
  say "open that URL yourself"
fi
