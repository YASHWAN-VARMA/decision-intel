# Submission checklist

Everything below was checked against this checkout on 17 December 2026. Where a number is quoted, the
command that produces it is named.

## Done and in the repo

- **Curated case base** of 68 documented decisions with sources, documented outcomes, success and failure
  factors and transfer limits (`backend/app/dataset/cases.jsonl`): 51 domains, 111 source entries from 95
  distinct publishers, 76 with a link. Evidence grades: 41 high, 26 medium, 1 low. 13 of the 68 are Indian.
- **Hybrid retrieval** over mechanisms, wording and embeddings, with a domain gate that requires a shared
  domain rather than a shared circumstance dimension. Bundled 41-query bench, measured 2026-12-17 with the
  quantized embedding model: hit@1 0.951, hit@3 1.000, recall@3 0.988, nonsense queries return nothing (3/3).
  Without an embedding model: hit@1 0.927, hit@3 0.951, nonsense 3/3. Measured 2026-12-18, after the three
  duplicate records were merged. Reproduce with
  `.venv/bin/python -m unittest tests.test_regressions` from `backend/`, or the bench script in the README.
- **Three paced model calls** (understand, transfer, impact) plus a revision call, with confidence computed
  in Python from nine weighted components (`WEIGHTS` in `backend/app/pipeline.py`) and every claim labelled
  verified, inference, user claim or hypothetical.
- **Hindsight persistent memory**: the 68 case documents retained into its case bank, plus lessons from
  recorded outcomes, prior analyses and typed notes. Every analysis recalls from those banks and shows the
  memory ids and sources in the evolution view.
- **The learning loop, wired and measured**: recording a verified outcome retains the lesson, then Hindsight
  reflects over the lessons bank (bounded at 45 s, `REFLECT_TIMEOUT_S`) and returns guidance. That guidance
  is stored, carried into the next analysis as its own labelled prompt block, and rendered on screen as a
  GUIDANCE card, separate from any cited case. Measured live on the 71-case build of 17 December 2026: 1,188
  characters of guidance, returned on the next analysis, cited nowhere as a source. On the current 68-case
  build the card runs 872 characters on the demo scenario (18 December 2026, commit `168848a`).
- **Offline regression suite**: `cd backend && python -m unittest discover -s tests`, 58 tests, no network,
  no keys, no memory service. CI runs it on every push to main and on pull requests.
- **Recorded run for the fallback path**: `backend/app/dataset/recorded_run.json`, inserted by
  `scripts/seed_demo.py`, which prints the scenario URL to open. The analyses carry `recorded: true` and the
  UI shows a "recorded run" badge.
- **Five panels plus the memory-on/memory-off ablation**, in conFluX's palette: inline call marker,
  confidence as the loudest number, quiet mono ids.
- **Band agent**: `band_agent.py` answers in the room through the same `/api/memory/ask` route the app uses,
  citing the memory ids it used. Verified in the room: asked plainly, "What happened when cities introduced
  congestion charges on vehicles entering the city centre?" answers with the London and Singapore cases.

## Needs Yash

1. Set the demo key in `.env` and `.hindsight.env`, then run `./scripts/preflight.sh`.
2. For the Band room: `cp agent_config.example.yaml agent_config.yaml`, fill in the agent id and key from
   app.band.ai (gitignored), then `bash band.sh`. Python 3.11+ is needed for that path only.

## Demo path, in order

1. `./scripts/preflight.sh` — starts Hindsight, the backend and the frontend, and runs one warm-up analysis.
   Wait for `preflight: ok`.
2. Open http://127.0.0.1:8010 (the port the script prints).
3. Type the scenario: a cordon charge on vehicles entering the city centre, with the decision and context.
4. Press **Analyse**. The run trace names each stage: reading the situation, retrieving prior memory,
   analysing comparable cases, predicting impacts, explaining what changed.
5. Point at the confidence card: nine components, each shown, and the baseline it has to beat.
6. Add the new information in panel 1 and press **Recompute prediction**.
7. Point at panel 3: the two confidences, what changed, and the memory ids with sources credited for the move.
8. In panel 4, record the real outcome with its source, marked verified. Then ask the room a question, or run
   another analysis, and point at the GUIDANCE card: the instruction distilled from that outcome, labelled
   apart from cited cases.
9. If the live run degrades or the network fails: `.venv/bin/python scripts/seed_demo.py`, open the scenario
   it prints, and say: "The live model is rate-limited right now, so I am showing you the same two versions
   from a recorded run of this exact pipeline - nothing here is mocked, it is real output captured earlier."
   Then walk the same panels.

## Known limits

- Authentication, multi-user isolation and streaming progress are not built.
- On a 2 GB machine Hindsight and the backend compete for one ONNX model; run the backend with
  `EMBEDDING_MODEL_DIR=/tmp/no-model-dir` so only Hindsight holds one.
- The ask path depends on Hindsight being up: if the backend starts before it, `/api/health` reports the
  labelled development adapter and every answer says it has nothing stored.
