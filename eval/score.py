"""Apply the pre-registered scoring rule to one run.

Reads eval/scenarios.json (recorded direction and losers, fixed before any run), eval/matching.json
(which predicted entry denotes the main affected group, and which predicted group denotes each
recorded loser), the run's analyses and the blind ratings. Writes score_table-<label>.json and prints
the aggregate.

Usage: python3 eval/score.py [--label run2]
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
argv = sys.argv[1:]
label = os.environ.get("EVAL_LABEL", "run1")
if "--label" in argv:
    label = argv[argv.index("--label") + 1]

RUNS = HERE / ("runs" if label == "run1" else f"runs-{label}")
RATINGS = HERE / ("ratings.json" if label == "run1" else f"ratings-{label}.json")
OUT = HERE / ("score_table.json" if label == "run1" else f"score_table-{label}.json")


def main() -> None:
    scenarios = {c["case_id"]: c for c in json.load(open(HERE / "scenarios.json"))}
    match_file = HERE / ("matching.json" if label == "run1" else f"matching-{label}.json")
    matching = json.load(open(match_file))
    ratings = json.load(open(RATINGS))
    rows, hits, loser_cases, loser_hits = [], 0, 0, 0
    for cid, s in scenarios.items():
        path = RUNS / f"{cid}.json"
        if not path.exists():
            print(f"{cid}: no run yet")
            continue
        pred = json.load(open(path))["analysis"]["prediction"]
        entries = {e["group"]: e for e in pred["impacts"]}
        rated = ratings.get(cid, {})
        main_entry = matching[cid]["main_entry"]
        predicted = rated[main_entry]["direction"] if main_entry in rated else None
        mechanical = None
        if main_entry in entries:
            b = len([x for x in entries[main_entry]["benefits"] if x.strip() and "none" not in x.lower()])
            d = len([x for x in entries[main_entry]["disadvantages"] if x.strip() and "none" not in x.lower()])
            mechanical = "favourable" if b > d else ("unfavourable" if d > b else "mixed")
        hit = predicted == s["recorded_direction"]
        hits += hit
        predicted_losers = [g for g, v in rated.items()
                            if v["direction"] == "unfavourable"
                            or (v["direction"] == "mixed" and entries.get(g, {}).get("disadvantages"))]
        overlap = None
        if s["recorded_losers"]:
            loser_cases += 1
            mapped = [matching[cid]["loser_map"].get(l) for l in s["recorded_losers"]]
            overlap = any(m in predicted_losers for m in mapped if m)
            loser_hits += bool(overlap)
        rows.append(dict(case=cid, domain=s["domain"], main_group=s["main_group"],
                         main_entry=main_entry, recorded=s["recorded_direction"], predicted=predicted,
                         mechanical=mechanical, hit=hit, confidence=round(pred["confidence"], 2),
                         predicted_losers=predicted_losers, loser_overlap=overlap,
                         retrieved=[c["case_id"] for c in json.load(open(path))["analysis"]["cases"]],
                         stages=[(x["stage"], x["status"]) for x in json.load(open(path))["analysis"]["stages"]]))
        print(f"{cid:<30} recorded={s['recorded_direction']:<12} predicted={str(predicted):<12} "
              f"hit={str(hit):<5} loser_overlap={overlap}")
    json.dump(rows, open(OUT, "w"), indent=1)
    print(f"\nlabel={label}  direction hits {hits}/{len(rows)}  "
          f"loser overlap {loser_hits}/{loser_cases}  (wrote {OUT.name})")


main()
