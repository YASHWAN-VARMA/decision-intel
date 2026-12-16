"""Warm-up analysis for scripts/preflight.sh: one real run, printed stage by stage.

Exit 0 every stage ok, 2 a stage came back degraded, 1 the run itself failed.
"""
import json
import sys
import urllib.request

base = sys.argv[1]


def post(path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=180).read().decode())


try:
    scenario = post("/api/scenarios", {
        "title": "Preflight: a statutory four-day week",
        "decision": "Introduce a statutory four-day working week at full pay for all employees.",
        "context": "A middle-income country whose capital is services-heavy, with a large industrial base "
                   "and a statutory 48-hour week.",
    })
    analysis = post(f"/api/scenarios/{scenario['scenario_id']}/analyse", {})
except Exception as exc:  # noqa: BLE001 - the message is the point
    print(f"   the warm-up analysis failed: {exc}", file=sys.stderr)
    sys.exit(1)

stages = analysis["stages"]
embedding = next((c["score_breakdown"].get("embedding") for c in analysis["cases"]), None)
print(f"   scenario {scenario['scenario_id']} - v{analysis['version']} - "
      f"confidence {analysis['prediction']['confidence']} - {len(analysis['cases'])} cases - "
      f"embedding channel {embedding}")
for s in stages:
    mark = "ok  " if s["status"] == "ok" else s["status"].ljust(4)
    extra = f"  ({s['retries']} retries)" if s.get("retries") else ""
    extra += f"  via {s['provider']}" if s.get("provider") else ""
    print(f"   {mark} {s['stage']:<10} {s['latency_ms']:>7} ms{extra}")
sys.exit(2 if any(s["status"] != "ok" for s in stages) else 0)
