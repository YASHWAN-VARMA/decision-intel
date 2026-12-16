#!/usr/bin/env python3
"""Retain every case in the Hindsight case bank, resumably.

    .venv/bin/python scripts/ingest_memory.py                # up to 20 minutes of work, then stop
    .venv/bin/python scripts/ingest_memory.py --minutes 5     # a shorter slice
    .venv/bin/python scripts/ingest_memory.py --status        # how many cases are in the log
    .venv/bin/python scripts/ingest_memory.py --reset         # forget the log and start over

Hindsight extracts facts with its own LLM, which is slow on a free provider, so this runs in
slices and can be re-run as often as needed: each case is recorded in the ingest log only after
Hindsight accepted it, so a resumed run picks up where the last one stopped.

Before it trusts that log it asks Hindsight whether the bank actually holds anything, and clears
the log for that bank if it does not. That is the same self-healing check the analysis path uses.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.dataset.loader import load_cases  # noqa: E402
from app.pipeline import Pipeline, case_document  # noqa: E402
from app.store import Store  # noqa: E402

BACKOFF_SECONDS = (15, 30, 60, 120)


async def retain_one(pipe: Pipeline, case) -> bool:
    for attempt, pause in enumerate(BACKOFF_SECONDS, start=1):
        try:
            await pipe.memory.aretain(
                bank_id=pipe.bank_cases,
                content=case_document(case),
                context="curated historical case base",
                document_id=f"case:{case.case_id}",
                metadata={
                    "case_id": case.case_id,
                    "source": case.sources[0].title if case.sources else "",
                    "evidence_quality": case.evidence_quality,
                },
                tags=["case", case.domain],
            )
            pipe.store.mark_ingested(f"case:{case.case_id}", pipe.bank_cases)
            return True
        except Exception as exc:  # noqa: BLE001 - a throttled provider is expected here
            wait = pause
            print(f"   retry {attempt}/{len(BACKOFF_SECONDS)} for {case.case_id} in {wait}s: {str(exc)[:120]}",
                  flush=True)
            await asyncio.sleep(wait)
    return False


async def main() -> int:
    parser = argparse.ArgumentParser(description="Retain every case in the Hindsight case bank.")
    parser.add_argument("--minutes", type=float, default=20.0, help="stop after this long and leave the rest for a later run")
    parser.add_argument("--status", action="store_true", help="report what the log says and exit")
    parser.add_argument("--reset", action="store_true", help="drop the ingest log for the case bank first")
    parser.add_argument("--force", action="store_true", help="re-retain cases the log already lists")
    args = parser.parse_args()

    cases = load_cases()
    pipe = Pipeline(Store())
    if pipe.memory_state.get("backend") != "hindsight":
        print(f"memory backend is {pipe.memory_state.get('backend')!r}, not hindsight: nothing to do", file=sys.stderr)
        return 1

    if args.status:
        done = sum(1 for c in cases if pipe.store.already_ingested(f"case:{c.case_id}"))
        print(f"ingest log: {done}/{len(cases)} cases recorded for {pipe.bank_cases}")
        empty = await pipe.memory.abank_is_empty(pipe.bank_cases)
        print(f"hindsight bank empty: {empty}  (None means the check could not reach the server)")
        return 0

    if args.reset:
        dropped = pipe.store.forget_ingested(pipe.bank_cases)
        print(f"cleared {dropped} ingest rows for {pipe.bank_cases}")

    empty = await pipe.memory.abank_is_empty(pipe.bank_cases)
    if empty is True:
        dropped = pipe.store.forget_ingested(pipe.bank_cases)
        if dropped:
            print(f"bank was empty while the log held {dropped} rows: re-ingesting all cases")

    todo = [c for c in cases if args.force or not pipe.store.already_ingested(f"case:{c.case_id}")]
    print(f"{len(todo)} of {len(cases)} cases to retain into {pipe.bank_cases}", flush=True)

    started = time.monotonic()
    deadline = started + args.minutes * 60
    done = failed = 0
    for case in todo:
        if time.monotonic() >= deadline:
            print("time slice used up; re-run to continue", flush=True)
            break
        t0 = time.monotonic()
        ok = await retain_one(pipe, case)
        took = time.monotonic() - t0
        if ok:
            done += 1
            print(f"   ok   {case.case_id:<34} {took:6.1f}s  ({done} this run)", flush=True)
        else:
            failed += 1
            print(f"   FAIL {case.case_id:<34} {took:6.1f}s", flush=True)
            if failed >= 3:
                print("three failures in a row: stopping so we do not hammer the provider", flush=True)
                break

    elapsed = time.monotonic() - started
    remaining = sum(1 for c in cases if not pipe.store.already_ingested(f"case:{c.case_id}"))
    print(f"\nretained {done}, failed {failed}, {remaining} left, {elapsed / 60:.1f} minutes", flush=True)
    return 0 if remaining == 0 else 3


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
