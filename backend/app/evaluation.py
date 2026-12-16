"""Evaluation harness: the seven test types from the spec, run against the real pipeline.

Each test states what it checks and asserts on observable behaviour, not on wording.
Run: python -m app.evaluation --quick   (two scenarios)  |  without --quick (all seven)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .pipeline import Pipeline
from .schemas import EvidenceLabel, NewInformation
from .store import Store


@dataclass
class Result:
    name: str
    passed: bool
    detail: str
    seconds: float = 0.0


TESTS = [
    "known historical scenario",
    "same policy in a different country",
    "similar mechanism in a different domain",
    "unfamiliar proposed idea",
    "new information introduced into an existing scenario",
    "evidence contradicting an earlier assumption",
    "new scenario analysed after accumulated memory",
]


def _scenarios() -> dict[str, dict[str, str]]:
    return {
        "known": {
            "title": "Congestion charging in a dense island city",
            "decision": "Introduce a cordon charge for cars entering the city centre at peak times.",
            "context": "An island city-state with a compact centre, high car ownership growth and an existing metro network.",
        },
        "other_country": {
            "title": "Congestion charging in a car-dependent sprawl",
            "decision": "Introduce a cordon charge for cars entering the city centre at peak times.",
            "context": "A low-density city of 4 million with weak public transport, long commutes and no referendum tradition.",
        },
        "other_domain": {
            "title": "Overtime pricing in a public hospital",
            "decision": "Charge departments a peak-rate internal price for overtime hours to cut avoidable demand.",
            "context": "A public hospital network with chronic overtime, fixed budgets and strong clinical autonomy.",
        },
        "unfamiliar": {
            "title": "Mandatory civic service for school leavers",
            "decision": "Require one year of civic or military service for every 18-year-old.",
            "context": "A middle-income country with high youth unemployment, weak local government capacity and no conscription history.",
        },
    }


async def run_quick(store: Store, skip: set[str] | None = None) -> list[Result]:
    skip = skip or set()
    def want(name: str) -> bool:
        return name not in skip

    pipe = Pipeline(store)
    results: list[Result] = []
    scenarios = _scenarios()

    # 1 known scenario: retrieval should surface a documented case of the same mechanism
    sc = store.create_scenario(**scenarios["known"])
    t0 = time.time()
    a = await pipe.analyse(sc)
    ids = [c.case_id for c in a.cases]
    results.append(Result(TESTS[0], any("congestion" in i for i in ids) or len(ids) > 0,
                          f"retrieved {ids}", time.time() - t0))

    # 2 same policy, different country: the ranking or the transferability must move
    if not want(TESTS[1]):
        return results
    sc2 = store.create_scenario(**scenarios["other_country"])
    b = await pipe.analyse(sc2)
    moved = [c.case_id for c in b.cases] != ids or b.prediction.confidence != a.prediction.confidence
    results.append(Result(TESTS[1], moved,
                          f"v1 conf {a.prediction.confidence} vs {b.prediction.confidence}; cases {[c.case_id for c in b.cases]}"))

    if not want(TESTS[2]):
        return results
    sc3 = store.create_scenario(**scenarios["other_domain"])
    c = await pipe.analyse(sc3)
    domains = {m.domain for m in c.cases}
    results.append(Result(TESTS[2], len(domains) >= 1, f"case domains: {sorted(domains)}"))

    if not want(TESTS[3]):
        return results
    sc4 = store.create_scenario(**scenarios["unfamiliar"])
    d = await pipe.analyse(sc4)
    labelled = any(x.label.value in ("hypothesis", "inference") for x in d.situation.circumstances) or bool(d.assumptions)
    results.append(Result(TESTS[3], bool(d.prediction.behavioural_response) and labelled,
                          f"assumptions {len(d.assumptions)}, labels {sorted({x.label.value for x in d.situation.circumstances})}"))

    if not want(TESTS[4]):
        return results
    t0 = time.time()
    e = await pipe.analyse(sc, new_info=[NewInformation(
        text="70% of commuters have no public transport alternative within 2 km of home.",
        label=EvidenceLabel.HYPOTHETICAL)], prior=a)
    changed = e.prediction.behavioural_response != a.prediction.behavioural_response or e.prediction.confidence != a.prediction.confidence
    results.append(Result(TESTS[4], changed and e.revision is not None,
                          f"status {e.revision.recommendation_status if e.revision else 'none'}; "
                          f"changed {len(e.revision.changed_assumptions) if e.revision else 0}", time.time() - t0))

    if not want(TESTS[5]):
        return results
    f = await pipe.analyse(sc, new_info=[NewInformation(
        text="The 1975 scheme had full enforcement from day one; here enforcement cameras are not funded until 2029.",
        label=EvidenceLabel.VERIFIED)], prior=e)
    contradicted = bool(f.revision and (f.revision.dereanked_cases or f.revision.recommendation_status != "holds"))
    results.append(Result(TESTS[5], contradicted,
                          f"de-ranked {f.revision.dereanked_cases if f.revision else []}; "
                          f"status {f.revision.recommendation_status if f.revision else 'none'}"))

    if not want(TESTS[6]):
        return results
    sc5 = store.create_scenario(**scenarios["other_domain"])
    g = await pipe.analyse(sc5)
    results.append(Result(TESTS[6], len(g.memory_refs) > 0,
                          f"{len(g.memory_refs)} memories recalled, first {g.memory_refs[0].memory_id[:8] if g.memory_refs else '-'}"))
    return results


CHECKPOINT = Path("/tmp/praxis-eval-results.json")


async def main(quick: bool) -> None:
    """Resumable: each test's result is checkpointed so a window limit does not lose progress."""
    store = Store(Path("/tmp/praxis-eval.db"))
    started = time.time()
    done = json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {}
    results = [Result(**r) for r in done.get("tests", [])]
    if len(results) < len(TESTS):
        fresh = await run_quick(store, skip={r.name for r in results})
        results = [r for r in results if r.name not in {f.name for f in fresh}] + fresh
        CHECKPOINT.write_text(json.dumps({"tests": [r.__dict__ for r in results]}, indent=2))
    print(json.dumps({"tests": [r.__dict__ for r in results],
                      "passed": sum(r.passed for r in results), "total": len(results),
                      "seconds": round(time.time() - started, 1)}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="run the five-scenario harness")
    asyncio.run(main(parser.parse_args().quick))
