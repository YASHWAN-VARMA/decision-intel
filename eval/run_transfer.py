"""Transfer experiment: does a lesson learned from case A move a different decision B the right way?

The rule is stated in eval/TRANSFER-EXPERIMENT.md before any run. This script only runs the app's own
pipeline and writes the raw analyses; scoring is done from the JSON it writes.

Usage: python3 eval/run_transfer.py [pair-id ...]
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "transfer"
OUT.mkdir(exist_ok=True)

KEY_FILE = Path("/home/sandbox/.vault/gemini-api-key-decision-intel-cff00e/password")

os.environ["CASE_FILE"] = str(ROOT / "backend/app/dataset/cases.jsonl")
os.environ["DB_PATH"] = str(OUT / "transfer.db")
os.environ["MEMORY_BACKEND"] = "hindsight"
os.environ["LLM_PROVIDER"] = "gemini"
os.environ["LLM_MODEL"] = "gemini-3.5-flash-lite"
os.environ["LLM_MIN_INTERVAL_S"] = "10"
os.environ["LLM_FALLBACK_PROVIDER"] = ""
os.environ["LLM_TIMEOUT_S"] = "150"
os.environ["HINDSIGHT_BASE_URL"] = "http://127.0.0.1:8888"
os.environ["HINDSIGHT_BANK_PREFIX"] = "transfer-eval"
if not os.environ.get("GEMINI_API_KEY"):
    os.environ["GEMINI_API_KEY"] = KEY_FILE.read_text().strip()

sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402

from app.dataset.loader import case_by_id, load_cases  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.retrieval import tokens  # noqa: E402
from app.store import Store  # noqa: E402

# pair id, lesson source case, target scenario case, one line on why the lesson applies
PAIRS = [
    ("london-to-sugar-tax", "uk-london-congestion-charge-2003", "mex-sugar-tax-2014",
     "a price on the behaviour cut the behaviour, and the harm predicted for the taxed market did not appear"),
    ("hoy-to-demonetisation", "mx-hoy-no-circula-1989", "ind-demonetisation-2016",
     "a blunt overnight restriction is gamed, and the people it targets absorb the damage"),
    ("kurzarbeit-to-35-hour", "de-kurzarbeit-2008", "fr-35-hour-week-1998",
     "working-time rules land differently depending on whether employers adjust hours or headcount"),
    ("flood-to-uhc", "in-operation-flood-1970", "th-uhc-2002",
     "delivery through trusted local institutions is what reaches informal workers"),
    ("basic-income-to-mgnrega", "fin-basic-income-2017", "in-mgnrega-2005",
     "a cash-like guarantee raises welfare more than it changes employment"),
]


def direction_for(analysis, main_group: str) -> tuple[str, str]:
    """The app's own net_direction for the impact whose group best matches the recorded main group."""
    wanted = set(tokens(main_group))
    best = None
    for impact in analysis.prediction.impacts:
        overlap = len(wanted & set(tokens(impact.group)))
        if best is None or overlap > best[0]:
            best = (overlap, impact)
    if best is None:
        return "", "no impacts"
    impact = best[1]
    net = getattr(impact, "net_direction", None)
    value = getattr(net, "value", net) or ""
    return str(value), impact.group


async def clear_bank(client: httpx.AsyncClient, bank: str) -> None:
    try:
        await client.delete(f"/v1/default/banks/{bank}/memories")
    except Exception:
        pass


async def main() -> None:
    wanted = set(sys.argv[1:])
    store = Store()
    pipe = Pipeline(store)
    scenarios = {s["case_id"]: s for s in json.loads((HERE / "scenarios-ext.json").read_text())}
    print(f"memory={pipe.memory_state.get('backend')} model={pipe.llm.model} "
          f"cases={len(pipe.cases)} banks={pipe.bank_lessons},{pipe.bank_scenarios}", flush=True)

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8888", timeout=30) as client:
        for pair_id, a_id, b_id, why in PAIRS:
            if wanted and pair_id not in wanted:
                continue
            out = OUT / f"{pair_id}.json"
            if out.exists():
                print(f"{pair_id}: already run, skipped", flush=True)
                continue
            a, b = case_by_id(a_id), case_by_id(b_id)
            if a is None or b is None:
                print(f"{pair_id}: missing case {a_id if a is None else b_id}", flush=True)
                continue
            target = scenarios[b_id]
            started = time.time()
            # isolate: the only lesson available is the one just learned from A
            await clear_bank(client, pipe.bank_lessons)
            await clear_bank(client, pipe.bank_scenarios)
            lesson = "; ".join(a.documented_outcomes[:2])
            source = (a.sources[0].title + ", " + str(a.sources[0].year)) if a.sources else a.title
            retained = await pipe.remember_lesson(
                f"transfer-{pair_id}", lesson, source, analysis_id=None, outcome_id=None,
                subject=f"{a.title}: {a.decision}")
            print(f"{pair_id}: lesson retained as {retained.get('document_id')} "
                  f"guidance={len(retained.get('guidance') or '')}", flush=True)
            scenario = store.create_scenario(target["title"], target["decision"], target["context"])
            off = await pipe.analyse(scenario, memory_off=True)
            on = await pipe.analyse(scenario, prior=None)
            off_dir, off_group = direction_for(off, target["main_group"])
            on_dir, on_group = direction_for(on, target["main_group"])
            cited = [m.text[:80] for m in on.memory_refs if m.text.startswith("Verified outcome")]
            payload = {
                "pair": pair_id, "why": why,
                "lesson_from": {"case_id": a_id, "title": a.title, "source": source, "lesson": lesson},
                "target": {"case_id": b_id, "title": target["title"], "domain": target.get("domain"),
                           "recorded_direction": target["recorded_direction"],
                           "main_group": target["main_group"]},
                "off": {"direction": off_dir, "group": off_group, "confidence": off.prediction.confidence,
                        "baseline": off.prediction.confidence_baseline,
                        "memories": len(off.memory_refs), "cases": len(off.cases),
                        "guidance": len(off.guidance or ""),
                        "stages": [s.status for s in off.stages]},
                "on": {"direction": on_dir, "group": on_group, "confidence": on.prediction.confidence,
                       "baseline": on.prediction.confidence_baseline,
                       "memories": len(on.memory_refs), "cases": len(on.cases),
                       "guidance": len(on.guidance or ""), "lesson_cited": cited,
                       "stages": [s.status for s in on.stages]},
                "seconds": round(time.time() - started, 1),
            }
            out.write_text(json.dumps(payload, indent=1, ensure_ascii=False))
            print(f"{pair_id}: off={off_dir} on={on_dir} recorded={target['recorded_direction']} "
                  f"cited={bool(cited)} in {payload['seconds']}s", flush=True)


asyncio.run(main())
print("done", flush=True)
