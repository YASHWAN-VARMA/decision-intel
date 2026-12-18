"""Held-out prediction evaluation: run Delphic's own pipeline on eight pre-written scenarios.

Frozen inputs: eval/scenarios.json (scenarios), eval/cases_heldout.jsonl (corpus of 63, the eight
held out), eval/PREREGISTRATION.md (scoring rule). This script only runs the app's pipeline and
writes the raw analyses; it computes no score.

Usage:
    python3 eval/run_eval.py                      # every case not yet run, label run1
    python3 eval/run_eval.py --label run2         # a second run after a code change
    python3 eval/run_eval.py ie-plastic-bag-levy-2002 [more ids]   # only these cases

Env:
    GEMINI_API_KEY   the provider key (or EVAL_KEY_FILE, a file holding it, mode 0600)
    EVAL_LABEL       same as --label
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

argv = sys.argv[1:]
label = os.environ.get("EVAL_LABEL", "run1")
if "--label" in argv:
    i = argv.index("--label")
    label = argv[i + 1]
    del argv[i:i + 2]
wanted = set(argv)

KEY_FILE = Path(os.environ.get("EVAL_KEY_FILE", "/home/sandbox/.vault/gemini-api-key-decision-intel-cff00e/password"))

os.environ["CASE_FILE"] = os.environ.get("EVAL_CORPUS", str(HERE / "cases_heldout.jsonl"))
os.environ["DB_PATH"] = str(HERE / f"eval-{label}.db")
os.environ["MEMORY_BACKEND"] = "dev"
os.environ["LLM_PROVIDER"] = "gemini"
os.environ["LLM_MODEL"] = "gemini-3.5-flash-lite"
os.environ["LLM_MIN_INTERVAL_S"] = "12"
os.environ["LLM_FALLBACK_PROVIDER"] = ""
os.environ["LLM_TIMEOUT_S"] = "120"
if not os.environ.get("GEMINI_API_KEY"):
    os.environ["GEMINI_API_KEY"] = KEY_FILE.read_text().strip()

sys.path.insert(0, str(ROOT / "backend"))

from app.pipeline import Pipeline  # noqa: E402
from app.store import Store  # noqa: E402

RUNS = HERE / ("runs" if label == "run1" else f"runs-{label}")
RUNS.mkdir(exist_ok=True)


async def main() -> None:
    scenarios = json.load(open(os.environ.get("EVAL_SCENARIOS", str(HERE / "scenarios.json"))))
    store = Store()
    pipe = Pipeline(store)
    print(f"label={label} corpus={len(pipe.cases)} model={pipe.llm.model} "
          f"memory={pipe.memory_state.get('backend')} key_present={bool(os.environ['GEMINI_API_KEY'])}", flush=True)
    for i, case in enumerate(scenarios, 1):
        if wanted and case["case_id"] not in wanted:
            continue
        out = RUNS / f"{case['case_id']}.json"
        if out.exists():
            print(f"[{i}/8] {case['case_id']}: already run, skipped", flush=True)
            continue
        started = time.time()
        scenario = store.create_scenario(case["title"], case["decision"], case["context"])
        print(f"[{i}/8] {case['case_id']}: analysing ({scenario.scenario_id})", flush=True)
        try:
            analysis = await pipe.analyse(scenario)
        except Exception as exc:  # a technical failure is logged, not hidden
            print(f"[{i}/8] {case['case_id']}: FAILED {type(exc).__name__}: {str(exc)[:300]}", flush=True)
            (RUNS / f"{case['case_id']}.error.txt").write_text(f"{type(exc).__name__}: {exc}\n")
            continue
        payload = {
            "case_id": case["case_id"],
            "label": label,
            "scenario_id": scenario.scenario_id,
            "scenario": {"title": case["title"], "decision": case["decision"], "context": case["context"]},
            "analysis": json.loads(analysis.model_dump_json()),
        }
        out.write_text(json.dumps(payload, indent=1, ensure_ascii=False))
        pred = analysis.prediction
        groups = [f"{x.group}:{len(x.benefits)}b/{len(x.disadvantages)}d" for x in pred.impacts]
        stage_note = ",".join(f"{s.stage}:{s.status}" for s in analysis.stages)
        print(f"[{i}/8] {case['case_id']}: done in {time.time()-started:.0f}s conf={pred.confidence:.2f} "
              f"cases={[m.case_id for m in analysis.cases]} groups={groups} stages=[{stage_note}]", flush=True)
        time.sleep(8)


asyncio.run(main())
print("all done", flush=True)
