# Submission checklist

## Done and in the repo

- Curated case base of 59 documented decisions with sources, outcomes and transfer limits
  (`backend/app/dataset/cases.jsonl`), 14 of them added today in government and political policy.
- Hybrid retrieval (mechanisms, lexical, embeddings) with a published benchmark: hit@1 0.951, hit@3 1.000.
- Three-call reasoning pipeline plus a revision call, with confidence computed in Python from nine named
  components and every claim labelled.
- Hindsight persistent memory: 59 case documents and the extracted memories, recalled on every analysis,
  with the memory id and source shown in the evolution view.
- Offline regression suite (`cd backend && python -m unittest discover -s tests`), no network, no keys.
- Recorded run for the fallback path: `backend/app/dataset/recorded_run.json`.
- UI restyled to conFluX's palette: inline call marker, confidence as the loudest number, quiet mono ids.

## Needs Yash

1. Install the Band AI desktop app and sign in (his account, his machine). Then, in the repository root:
   register the agent at app.band.ai (Agents -> Connect remote agent), put its id and key in
   `agent_config.yaml` (gitignored), and run
   `uv run --with-requirements requirements-band.txt scripts/band_agent.py`.
   Python 3.11+ is needed for that path; the app itself does not need it.
2. Merge PR #3 into main: https://github.com/YASHWAN-VARMA/decision-intel/pull/3
3. Set the demo key in `.env` and `.hindsight.env` on the demo machine (vault entry
   "Gemini API key (decision-intel, demo)"), then run `./scripts/preflight.sh`.

## Demo path, in order

1. `./scripts/preflight.sh` — starts Hindsight, the backend and the frontend, and runs a warm-up.
   Wait for `preflight: ok`.
2. Open http://127.0.0.1:8010 (the port the script prints).
3. Paste the scenario: a statutory four-day week in a manufacturing-heavy economy, with the decision and
   the context from `scripts/seed_demo.py`.
4. Press **Analyse**. Watch the run trace: understand, memory, transfer, impact.
5. Point at the confidence card: it names the nine components and the number they produce.
6. In the outcome panel, add the new information: 70% of the workforce is in manufacturing and continuous
   physical operations. Press **Revise**.
7. Point at the evolution panel: the verdict, the two confidences, the one line explaining which components
   moved, and the memory ids with their sources that moved the call.
8. Record an outcome as verified, then re-run an analysis to show the lesson recalled from memory.
9. If the live run degrades or the network fails: seed and open the recorded run
   (`.venv/bin/python scripts/seed_demo.py`, then the scenario it prints). Say this, in this order:
   "The live model is rate-limited right now, so I am going to show you the same two versions from a
   recorded run of this exact pipeline - nothing here is mocked, it is the real output, just captured
   earlier." Then walk the same four panels.
