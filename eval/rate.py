"""Blind direction rater for the held-out evaluation.

One call per affected-group entry. The rater sees only that entry (group name, level, benefits,
disadvantages, direct, indirect, short_term, long_term) and never the recorded outcome, the case id,
the decision or the scenario. Temperature 0, same prompt for every entry.

Usage:
    python3 eval/rate.py                     # label run1
    python3 eval/rate.py --label run2        # rate a second run
    python3 eval/rate.py --max-entries 6     # stop after six calls, resumable

Env:
    GEMINI_API_KEY   the provider key (or EVAL_KEY_FILE, a file holding it, mode 0600)
    EVAL_LABEL       same as --label
Writes the ratings file after every call, so an interrupted run resumes.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent

argv = sys.argv[1:]
label = os.environ.get("EVAL_LABEL", "run1")
if "--label" in argv:
    i = argv.index("--label")
    label = argv[i + 1]
    del argv[i:i + 2]
limit = 99
if "--max-entries" in argv:
    limit = int(argv[argv.index("--max-entries") + 1])

KEY_FILE = Path(os.environ.get("EVAL_KEY_FILE", "/home/sandbox/.vault/gemini-api-key-decision-intel-cff00e/password"))
KEY = os.environ.get("GEMINI_API_KEY") or KEY_FILE.read_text().strip()
MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MIN_INTERVAL_S = 12.0
RUNS = HERE / ("runs" if label == "run1" else f"runs-{label}")
RATINGS = HERE / ("ratings.json" if label == "run1" else f"ratings-{label}.json")

SYSTEM = (
    "You are scoring one entry from a forecast about how a decision affects one group. You are not "
    "told what actually happened and must not guess it. Judge only what this entry states."
)
PROMPT = """Entry for one affected group:

GROUP: {group} (level: {level})
BENEFITS: {benefits}
DISADVANTAGES: {disadvantages}
DIRECT: {direct}
INDIRECT: {indirect}
SHORT TERM: {short_term}
LONG TERM: {long_term}
BEHAVIOURAL RESPONSE: {behavioural}

Decide the net direction this entry states for the group:
- "favourable": net better off
- "unfavourable": net worse off
- "mixed": a genuine two-sided effect with no dominant sign

Judge dominance from the whole entry, not from whether a list is non-empty. An entry that says
"none identified" for one side and names effects on the other is one-sided. Weigh the size and
durability of the effects as the entry describes them.

Return only JSON: {{"direction": "favourable|unfavourable|mixed", "reason": "<one sentence>"}}"""


def _fmt(items) -> str:
    items = [str(i).strip() for i in (items or []) if str(i).strip()]
    return "; ".join(items) if items else "(none)"


def ask(entry: dict, behavioural: str) -> dict:
    body = {
        "model": MODEL,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": PROMPT.format(
                group=entry.get("group", ""), level=entry.get("level", ""),
                benefits=_fmt(entry.get("benefits")), disadvantages=_fmt(entry.get("disadvantages")),
                direct=_fmt(entry.get("direct")), indirect=_fmt(entry.get("indirect")),
                short_term=_fmt(entry.get("short_term")), long_term=_fmt(entry.get("long_term")),
                behavioural=(behavioural or "(none)")[:300])},
        ],
    }
    for _attempt in range(4):
        r = httpx.post(URL, headers={"Authorization": f"Bearer {KEY}"}, json=body, timeout=90)
        if r.status_code == 429:
            wait = float(r.headers.get("retry-after") or 30)
            print(f"  429, waiting {wait:.0f}s", flush=True)
            time.sleep(min(wait, 65))
            continue
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
        # a reply occasionally carries a second object or trailing prose; take the first complete one
        start = text.find("{")
        payload = {}
        if start >= 0:
            try:
                payload, _end = json.JSONDecoder().raw_decode(text[start:])
            except json.JSONDecodeError:
                payload = {}
        direction = str(payload.get("direction", "")).strip().lower()
        if direction not in ("favourable", "unfavourable", "mixed"):
            raise ValueError(f"bad direction {direction!r} from {text[:200]!r}")
        return {"direction": direction, "reason": str(payload.get("reason", ""))[:400]}
    raise RuntimeError("rate limited four times")


def main() -> None:
    ratings = json.loads(RATINGS.read_text()) if RATINGS.exists() else {}
    done = 0
    for path in sorted(glob.glob(str(RUNS / "*.json"))):
        if "attempt1" in path:
            continue
        data = json.loads(Path(path).read_text())
        cid = data["case_id"]
        pred = data["analysis"]["prediction"]
        case_ratings = ratings.setdefault(cid, {})
        for entry in pred["impacts"]:
            group = entry["group"]
            if group in case_ratings:
                continue
            if done >= limit:
                RATINGS.write_text(json.dumps(ratings, indent=1, ensure_ascii=False))
                print(f"stopping after {done} entries", flush=True)
                return
            result = ask(entry, pred.get("behavioural_response", ""))
            case_ratings[group] = result
            done += 1
            RATINGS.write_text(json.dumps(ratings, indent=1, ensure_ascii=False))
            print(f"{cid} :: {group} -> {result['direction']} ({result['reason'][:90]})", flush=True)
            time.sleep(MIN_INTERVAL_S)
    RATINGS.write_text(json.dumps(ratings, indent=1, ensure_ascii=False))
    print("all entries rated", flush=True)


main()
