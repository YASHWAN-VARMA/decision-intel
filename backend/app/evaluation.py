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

    def save(result: "Result") -> "Result":
        """Write after every test, so a window limit never loses completed work."""
        existing = json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {"tests": []}
        by_name = {r["name"]: r for r in existing.get("tests", [])}
        by_name[result.name] = result.__dict__
        CHECKPOINT.write_text(json.dumps({"tests": list(by_name.values())}, indent=2))
        return result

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
    results.append(save(Result(TESTS[0], any(i in ("sg-erp-congestion-1975", "se-stockholm-congestion-2006") for i in ids),
                          f"retrieved {ids}", time.time() - t0)))

    # 2 same policy, different country: the ranking or the transferability must move
    if not want(TESTS[1]):
        return results
    sc2 = store.create_scenario(**scenarios["other_country"])
    b = await pipe.analyse(sc2)
    moved = [c.case_id for c in b.cases] != ids or b.prediction.confidence != a.prediction.confidence
    results.append(save(Result(TESTS[1], moved,
                          f"v1 conf {a.prediction.confidence} vs {b.prediction.confidence}; cases {[c.case_id for c in b.cases]}")))

    if not want(TESTS[2]):
        return results
    sc3 = store.create_scenario(**scenarios["other_domain"])
    c = await pipe.analyse(sc3)
    domains = {m.domain for m in c.cases}
    results.append(save(Result(TESTS[2], any(m.shared_mechanisms for m in c.cases), f"case domains: {sorted(domains)}")))

    if not want(TESTS[3]):
        return results
    sc4 = store.create_scenario(**scenarios["unfamiliar"])
    d = await pipe.analyse(sc4)
    labelled = len({x.dimension.value for x in d.situation.circumstances}) >= 4 and all(x.statement.strip() for x in d.situation.circumstances)
    results.append(save(Result(TESTS[3], bool(d.prediction.behavioural_response) and labelled,
                          f"assumptions {len(d.assumptions)}, labels {sorted({x.label.value for x in d.situation.circumstances})}")))

    if not want(TESTS[4]):
        return results
    t0 = time.time()
    e = await pipe.analyse(sc, new_info=[NewInformation(
        text="70% of commuters have no public transport alternative within 2 km of home.",
        label=EvidenceLabel.HYPOTHETICAL)], prior=a)
    changed = e.prediction.behavioural_response != a.prediction.behavioural_response or e.prediction.confidence != a.prediction.confidence
    results.append(save(Result(TESTS[4], changed and e.revision is not None,
                          f"status {e.revision.recommendation_status if e.revision else 'none'}; "
                          f"changed {len(e.revision.changed_assumptions) if e.revision else 0}", time.time() - t0)))

    if not want(TESTS[5]):
        return results
    f = await pipe.analyse(sc, new_info=[NewInformation(
        text="The 1975 scheme had full enforcement from day one; here enforcement cameras are not funded until 2029.",
        label=EvidenceLabel.VERIFIED)], prior=e)
    contradicted = bool(f.revision and (f.revision.dereanked_cases or f.revision.recommendation_status != "holds"))
    results.append(save(Result(TESTS[5], contradicted,
                          f"de-ranked {f.revision.dereanked_cases if f.revision else []}; "
                          f"status {f.revision.recommendation_status if f.revision else 'none'}")))

    if not want(TESTS[6]):
        return results
    sc5 = store.create_scenario(**scenarios["other_domain"])
    g = await pipe.analyse(sc5)
    results.append(save(Result(TESTS[6], len(g.memory_refs) > 0 and g.memory_refs[0].backend == "hindsight",
                          f"{len(g.memory_refs)} memories recalled, first {g.memory_refs[0].memory_id[:8] if g.memory_refs else '-'}")))
    return results


CHECKPOINT = Path("/tmp/praxis-eval-results.json")

BENCH_FILE = Path(__file__).resolve().parents[1] / "tests" / "retrieval_bench.json"


def run_retrieval_bench(limit: int = 3) -> dict:
    """Deterministic retrieval check: hit@1, hit@3, recall@3, and that a nonsense query returns nothing."""
    from .dataset.loader import load_cases
    from .retrieval import retrieve
    from .schemas import Circumstance, Dimension, Mechanism, Situation

    cases = load_cases()
    data = json.loads(BENCH_FILE.read_text())

    def call(row, k=limit):
        situation = Situation(summary=row["context"],
                              circumstances=[Circumstance(dimension=Dimension(d), statement="s")
                                             for d in row["dimensions"]])
        mechanisms = [Mechanism(name=n, description="", domain="policy", why_it_matters="")
                      for n in row["mechanisms"]]
        return [m.case_id for m in retrieve(cases, decision_text=row["query"], situation=situation,
                                            mechanisms=mechanisms, limit=k)]

    hits1 = hits3 = 0
    recall = 0.0
    misses = []
    for row in data["queries"]:
        got = call(row)
        found = [g for g in got if g in row["expected"]]
        hits1 += 1 if got and got[0] in row["expected"] else 0
        hits3 += 1 if found else 0
        recall += len(found) / len(row["expected"])
        if not found:
            misses.append({"query": row["query"][:60], "expected": row["expected"], "got": got})
    nonsense = [{"query": row["query"][:40], "got": call(row)} for row in data["nonsense"]]
    n = max(1, len(data["queries"]))
    result = {
        "queries": len(data["queries"]),
        "hit_at_1": round(hits1 / n, 3),
        "hit_at_3": round(hits3 / n, 3),
        "recall_at_3": round(recall / n, 3),
        "misses": misses,
        "nonsense": nonsense,
    }
    result["passed"] = result["hit_at_3"] >= 0.90 and all(not row["got"] for row in nonsense)
    return result



async def run_tests(nums: list[int], store: Store) -> list[Result]:
    """Run specific tests, each self-contained, so a window limit cannot strand the suite."""
    pipe = Pipeline(store)
    scenarios = _scenarios()
    out: list[Result] = []

    def save(result: Result) -> Result:
        existing = json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {"tests": []}
        by_name = {r["name"]: r for r in existing.get("tests", [])}
        by_name[result.name] = result.__dict__
        CHECKPOINT.write_text(json.dumps({"tests": list(by_name.values())}, indent=2))
        return result

    if 4 in nums:
        sc = store.create_scenario(**scenarios["unfamiliar"])
        t0 = time.time()
        d = await pipe.analyse(sc)
        labelled = len({x.dimension.value for x in d.situation.circumstances}) >= 4 and all(x.statement.strip() for x in d.situation.circumstances)
        out.append(save(Result(TESTS[3], bool(d.prediction.behavioural_response) and labelled,
                               f"assumptions {len(d.assumptions)}, labels {sorted({x.label.value for x in d.situation.circumstances})}, "
                               f"cases {[c.case_id for c in d.cases]}", time.time() - t0)))
    if 5 in nums:
        sc = store.create_scenario(**scenarios["known"])
        t0 = time.time()
        a = await pipe.analyse(sc)
        e = await pipe.analyse(sc, new_info=[NewInformation(
            text="70% of commuters have no public transport alternative within 2 km of home.",
            label=EvidenceLabel.HYPOTHETICAL)], prior=a)
        changed = (e.prediction.behavioural_response != a.prediction.behavioural_response
                   or e.prediction.confidence != a.prediction.confidence)
        out.append(save(Result(TESTS[4], bool(changed and e.revision),
                               f"conf {a.prediction.confidence}->{e.prediction.confidence}; "
                               f"status {e.revision.recommendation_status if e.revision else 'none'}; "
                               f"changed {len(e.revision.changed_assumptions) if e.revision else 0}", time.time() - t0)))
    if 6 in nums:
        sc = store.create_scenario(**scenarios["known"])
        t0 = time.time()
        a = await pipe.analyse(sc)
        e = await pipe.analyse(sc, new_info=[NewInformation(
            text="Enforcement cameras are not funded until 2029.", label=EvidenceLabel.VERIFIED)], prior=a)
        f = await pipe.analyse(sc, new_info=[NewInformation(
            text="The 1975 scheme had full enforcement from day one; this city has none.", label=EvidenceLabel.VERIFIED)], prior=e)
        contradicted = bool(f.revision and (f.revision.dereanked_cases or f.revision.recommendation_status != "holds"))
        out.append(save(Result(TESTS[5], contradicted,
                               f"de-ranked {f.revision.dereanked_cases if f.revision else []}; "
                               f"status {f.revision.recommendation_status if f.revision else 'none'}", time.time() - t0)))
    if 7 in nums:
        sc = store.create_scenario(**scenarios["other_domain"])
        t0 = time.time()
        g = await pipe.analyse(sc)
        out.append(save(Result(TESTS[6], len(g.memory_refs) > 0 and g.memory_refs[0].backend == "hindsight",
                               f"{len(g.memory_refs)} memories recalled, first "
                               f"{g.memory_refs[0].memory_id[:8] if g.memory_refs else '-'}", time.time() - t0)))
    return out


async def main(quick: bool, tests: str = "") -> None:
    """Resumable: each test's result is checkpointed so a window limit does not lose progress."""
    store = Store(Path("/tmp/praxis-eval.db"))
    started = time.time()
    if tests:
        nums = [int(x) for x in tests.split(",") if x.strip()]
        await run_tests(nums, store)
        done = json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {"tests": []}
        results = [Result(**r) for r in done.get("tests", [])]
        print(json.dumps({"ran": nums, "tests": [r.__dict__ for r in results if r.name in {TESTS[n-1] for n in nums}],
                          "all_passed": sum(r.passed for r in results), "all_total": len(results),
                          "retrieval_bench": run_retrieval_bench()}, indent=2))
        return
    done = json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {}
    results = [Result(**r) for r in done.get("tests", [])]
    if len(results) < len(TESTS):
        fresh = await run_quick(store, skip={r.name for r in results})
        results = [r for r in results if r.name not in {f.name for f in fresh}] + fresh
    print(json.dumps({"tests": [r.__dict__ for r in results],
                      "passed": sum(r.passed for r in results), "total": len(results),
                      "retrieval_bench": run_retrieval_bench(),
                      "seconds": round(time.time() - started, 1)}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="run the whole harness")
    parser.add_argument("--test", default="", help="comma-separated test numbers, e.g. 4,7")
    args = parser.parse_args()
    asyncio.run(main(args.quick, args.test))
