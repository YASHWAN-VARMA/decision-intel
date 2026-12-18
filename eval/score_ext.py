"""Score the extended held-out set: the original eight (run 3, commit b22469e) plus the eight new cases.

Reads scenarios.json (original eight) and scenarios-ext.json (extension), the runs and blind ratings
of both, and the matching files. Prints the extended aggregate beside the original eight, per case.

Usage: python3 eval/score_ext.py
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL = ["ie-plastic-bag-levy-2002", "us-wells-fargo-2016", "de-kurzarbeit-2008",
            "lk-fertiliser-import-ban-2021", "us-juicero-2017", "in-tarl-pratham-2001",
            "deu-berlin-rent-cap-2020", "mx-hoy-no-circula-1989"]
EXT = ["cn-household-responsibility-1978", "in-operation-flood-1970", "in-green-revolution-punjab-1966",
       "us-401k-auto-enrolment-2000", "usa-prohibition-1920", "vn-doi-moi-1986",
       "id-inpres-schools-1973", "aus-compulsory-voting-1924", "in-mgnrega-2005", "mex-sugar-tax-2014",
       "th-uhc-2002", "us-nummi-1984", "us-kellogg-six-hour-1930", "ind-demonetisation-2016",
       "fr-35-hour-week-1998", "in-pulse-polio-1994"]


def load(cid, scenarios, matching, runs, ratings):
    path = runs / f"{cid}.json"
    if not path.exists():
        print(f"{cid}: no run")
        return None
    analysis = json.load(open(path))["analysis"]
    pred = analysis["prediction"]
    entries = {e["group"]: e for e in pred["impacts"]}
    rated = ratings.get(cid, {})
    main_entry = matching[cid]["main_entry"]
    predicted = rated[main_entry]["direction"] if main_entry in rated else None
    s = scenarios[cid]
    hit = predicted == s["recorded_direction"]
    predicted_losers = [g for g, v in rated.items()
                        if v["direction"] == "unfavourable"
                        or (v["direction"] == "mixed" and entries.get(g, {}).get("disadvantages"))]
    overlap = None
    if s["recorded_losers"]:
        mapped = [matching[cid]["loser_map"].get(l) for l in s["recorded_losers"]]
        overlap = any(m in predicted_losers for m in mapped if m)
    net_map = {"net_positive": "favourable", "net_negative": "unfavourable", "mixed": "mixed"}
    app_net = net_map.get((entries.get(main_entry) or {}).get("net_direction"), None)
    return dict(case=cid, domain=s["domain"], recorded=s["recorded_direction"], predicted=predicted,
                hit=hit, overlap=overlap, app_net=app_net,
                app_net_hit=(app_net == s["recorded_direction"]) if app_net else None,
                main_entry=main_entry, predicted_losers=predicted_losers,
                confidence=round(pred["confidence"], 2))


def main():
    orig_scen = {c["case_id"]: c for c in json.load(open(HERE / "scenarios.json"))}
    ext_scen = {c["case_id"]: c for c in json.load(open(HERE / "scenarios-ext.json"))}
    m_orig = json.load(open(HERE / "matching-run3.json"))
    m_ext = json.load(open(HERE / "matching-ext.json"))
    r_orig = json.load(open(HERE / "ratings-run3.json"))
    r_ext = json.load(open(HERE / "ratings-ext.json"))
    rows = []
    for cid in ORIGINAL:
        row = load(cid, orig_scen, m_orig, HERE / "runs-run3", r_orig)
        if row:
            rows.append(row)
    for cid in EXT:
        row = load(cid, ext_scen, m_ext, HERE / "runs-ext", r_ext)
        if row:
            rows.append(row)
    for row in rows:
        print(f"{row['case']:<34} recorded={row['recorded']:<12} predicted={str(row['predicted']):<12} "
              f"hit={str(row['hit']):<5} overlap={row['overlap']} app_net={row['app_net']}")
    hits = sum(1 for r in rows if r["hit"])
    loser_rows = [r for r in rows if r["overlap"] is not None]
    overlaps = sum(1 for r in loser_rows if r["overlap"])
    net_rows = [r for r in rows if r["app_net_hit"] is not None]
    print(f"\nextended set: direction {hits}/{len(rows)}  loser overlap {overlaps}/{len(loser_rows)}  "
          f"app net_direction {sum(1 for r in net_rows if r['app_net_hit'])}/{len(net_rows)}")
    print(f"original eight: {sum(1 for r in rows[:8] if r['hit'])}/8   new sixteen: {sum(1 for r in rows[8:] if r['hit'])}/{len(rows)-8}")
    json.dump(rows, open(HERE / "score_table-ext.json", "w"), indent=1)


main()
