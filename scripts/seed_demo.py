#!/usr/bin/env python3
"""Seed a recorded demo run into the SQLite store.

    .venv/bin/python scripts/seed_demo.py            # insert (or replace) the recording
    .venv/bin/python scripts/seed_demo.py --print    # just show what the recording contains

Why this exists: the app is normally driven by a live model and a live Hindsight server. If the
venue network is down or every API key is refused, this puts a complete, real analysis pair plus a
verified outcome into the database so the panels, the memory attribution and the learning loop can
still be walked through. The analyses carry `recorded: true`, and the UI shows a "recorded run"
badge and a note saying so. It never mixes silently with a live run: the seeded scenario is its own
scenario, and every live analysis on it is a new version with recorded=false.

The recording itself is real output from an earlier live run of this pipeline (see the provenance
block inside the JSON). Nothing in it is invented for the demo.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.schemas import Analysis  # noqa: E402
from app.store import Store  # noqa: E402

RECORDING = ROOT / "backend" / "app" / "dataset" / "recorded_run.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the recorded demo run into the SQLite store.")
    parser.add_argument("--print", dest="show", action="store_true", help="print the recording and exit")
    parser.add_argument("--db", default=None, help="path to the SQLite file (defaults to the app's)")
    args = parser.parse_args()

    if not RECORDING.exists():
        print(f"no recording at {RECORDING}", file=sys.stderr)
        return 1
    seed = json.loads(RECORDING.read_text())

    if args.show:
        print(json.dumps(seed["provenance"], indent=2))
        print("scenario:", seed["scenario"]["title"])
        for a in seed["analyses"]:
            print(f"  v{a['version']}: confidence {a['prediction']['confidence']} · "
                  f"{len(a.get('cases', []))} cases · {len(a.get('memory_refs', []))} memory refs · "
                  f"revision {bool(a.get('revision'))}")
        print("outcome:", seed["outcome"]["outcome"][:120])
        return 0

    store = Store(args.db)
    scenario = store.create_scenario(seed["scenario"]["title"], seed["scenario"]["decision"], seed["scenario"]["context"])

    saved = []
    for payload in seed["analyses"]:
        payload = dict(payload)
        payload["scenario_id"] = scenario.scenario_id
        payload["analysis_id"] = f"an-recorded-{scenario.scenario_id[-6:]}-v{payload['version']}"
        payload["recorded"] = True
        analysis = Analysis.model_validate(payload)
        store.save_analysis(analysis)
        saved.append(analysis)

    outcome_id = store.record_outcome(
        scenario.scenario_id,
        saved[-1].analysis_id,
        seed["outcome"]["outcome"],
        seed["outcome"]["verified"],
        seed["outcome"]["source"],
    )

    memory_id = seed["outcome"].get("memory_id")
    if memory_id:
        # the id the lesson was retained as during the run this recording came from
        store.attach_outcome_memory(outcome_id, memory_id)

    print(f"seeded scenario {scenario.scenario_id} with {len(saved)} recorded versions and outcome {outcome_id}"
          + (f" (recorded memory id {memory_id})" if memory_id else ""))
    print(f"open http://127.0.0.1:8010/?scenario={scenario.scenario_id}")
    print("the evidence panel will show a 'recorded run' badge: it is a replay, not a live analysis")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
