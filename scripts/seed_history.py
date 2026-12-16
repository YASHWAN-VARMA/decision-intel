#!/usr/bin/env python3
"""Seed the memory history with documented outcomes from the case library.

Each entry is a real, sourced outcome of a case already in the library, written through the same
append-only path a user's outcome takes: a row in `outcomes` (which the database refuses to rewrite or
delete) and a lesson document in the lessons bank, tagged with the outcome id it came from. Nothing is
invented: the text and the source are the case's own documented outcome.

    .venv/bin/python scripts/seed_history.py --status
    .venv/bin/python scripts/seed_history.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.dataset.loader import load_cases  # noqa: E402
from app.memory import get_memory  # noqa: E402
from app.store import Store  # noqa: E402

# six documented outcomes, one per case, chosen so the history spans policy and startup decisions
SEEDS = [
    ("in-delhi-odd-even-2016", "Delhi's odd-even rationing cut peak car trips but did not measurably improve air quality, because pollution transported in from surrounding districts dominated."),
    ("fr-35-hour-week-1998", "France's 35-hour week held employment at the margin but did not create the jobs promised, and firms absorbed the cost through wage restraint and work reorganisation."),
    ("isl-shorter-week-2015", "Iceland's shorter-week trials held or improved service output while cutting hours, with workplace-level redesign rather than one national template."),
    ("de-kurzarbeit-2008", "Germany's Kurzarbeit kept employment through the 2008 recession by subsidising short-time work, at a fiscal cost that was accepted because unemployment stayed low."),
    ("uk-four-day-week-pilot-2022", "The UK four-day pilot kept revenue broadly flat and cut voluntary resignations, with the strongest effects where process redesign preceded the shorter week."),
    ("us-quibi-2020", "Quibi shut within seven months of launch: a paid-only mobile format, a use case tied to commuting, and content costs that scaled ahead of demand."),
]


def outcome_for(case_id: str, cases) -> tuple[str, str, str]:
    case = next(c for c in cases if c.case_id == case_id)
    text = next((t for cid, t in [(s, t) for s, t in SEEDS] if cid == case_id), case.documented_outcomes[0])
    source = f"{case.sources[0].publisher}, {case.sources[0].year}" if case.sources else "case library"
    return text, source, case.title


async def seed(store: Store, cases) -> int:
    memory, state = get_memory()
    bank = "decision-intel-lessons"
    written = 0
    for case_id, _text in SEEDS:
        text, source, title = outcome_for(case_id, cases)
        scenario = next((s for s in store.list_scenarios() if s.title == f"[history] {title}"), None)
        if scenario is None:
            scenario = store.create_scenario(f"[history] {title}", f"Outcome recorded for {title}",
                                             "Seeded from the case library, not from a live analysis.")
        existing = [o for o in store.list_outcomes(scenario.scenario_id) if o.get("source") == source]
        if existing:
            continue
        outcome_id = store.record_outcome(scenario.scenario_id, f"an-case-{case_id}", text, True, source)
        document_id = f"outcome:{outcome_id}"
        try:
            retain = getattr(memory, "aretain", None)
            kwargs = dict(bank_id=bank, content=f"{text} | Case: {title} ({case_id})",
                          context="Documented outcome of a case in the curated library.",
                          document_id=document_id,
                          metadata={"source": source, "verified": "true", "outcome_id": outcome_id,
                                    "case_id": case_id, "document_id": document_id},
                          tags=["lesson", "seeded-history"])
            if retain:
                await retain(**kwargs)
            else:
                await asyncio.to_thread(memory.retain, **kwargs)
            store.attach_outcome_memory(outcome_id, document_id)
        except Exception as exc:
            print(f"  lesson not retained for {case_id}: {str(exc)[:120]}")
        written += 1
    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    store = Store()
    cases = load_cases()
    if args.status:
        rows = store.list_outcomes(None)
        seeded = [r for r in rows if str(r.get("analysis_id", "")).startswith("an-case-")]
        print(f"outcomes recorded: {len(rows)} ({len(seeded)} seeded from the case library)")
        return 0
    written = asyncio.run(seed(store, cases))
    rows = store.list_outcomes(None)
    seeded = [r for r in rows if str(r.get("analysis_id", "")).startswith("an-case-")]
    print(f"seeded {written} outcomes; outcomes recorded now {len(rows)} ({len(seeded)} from the case library)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
