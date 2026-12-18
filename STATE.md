# Build state (17 Dec 2026, 17:35 IST)

Current state of the repository, not a diary. Anything here was checked against this checkout today.

## Working, and measured

- Case base: 68 cases, 51 domains, 111 source entries from 95 publishers (76 with links), evidence grades
  41 high / 26 medium / 1 low, 13 Indian cases. Three duplicate records were merged on 18 December 2026:
  MGNREGA, the London congestion charge and the Stockholm charge.
- Retrieval: mechanisms + wording + embeddings, with a domain gate. Bench 41 queries, quantized model:
  hit@1 0.951, hit@3 1.000, recall@3 0.988, nonsense empty 3/3. No embedding model: hit@1 0.927, hit@3 0.951,
  nonsense 3/3. Re-measured 2026-12-18 after the three merges.
- Pipeline: understand, transfer, impact, plus a revision call on recompute. Confidence from nine weighted
  components computed in Python (`WEIGHTS` in `backend/app/pipeline.py`).
- Memory: Hindsight 1.3.2 on embedded Postgres. Banks: `decision-intel-{cases,lessons,scenarios,notes}`.
  Case documents retained by `scripts/ingest_memory.py`; lessons and guidance written on a recorded outcome.
- Learning loop: verified outcome → lesson retained → `areflect` over the lessons bank (45 s bound) →
  guidance stored → carried into the next analysis as a labelled block → rendered as a GUIDANCE card.
- The ask path (`POST /api/memory/ask`): the curated retriever picks the cases, Hindsight supplies lessons,
  scenarios and notes, each bank is recalled separately, candidates are re-ranked against the question,
  zero-overlap memories are dropped, and the case bank gets a second recall on the question's keywords.
- Offline suite: 58 tests, `cd backend && python -m unittest discover -s tests`. CI green on main.
- Band: `band_agent.py` answers in the room through `/api/memory/ask`; verified in the room.

## Deliberately not built

- Authentication, multi-user isolation, streaming progress.
- No manual relevance veto on retrieved cases; the score breakdown and shared mechanisms are shown instead.

## Traps worth remembering

- A backend started before a pull keeps answering on 8010 while a second one fails to bind. Both start
  scripts now refuse a held port (`scripts/port_guard.sh`), and `/api/health` reports the commit the process
  was started from. Check `{"commit": ..., "mem": "hindsight"}` before believing an answer.
- Start Hindsight first and wait for `/health`, then the backend: the backend probes once at startup and runs
  the labelled development adapter for its whole life if the memory service is not up yet.
- On a 2 GB machine run the backend with `EMBEDDING_MODEL_DIR=/tmp/no-model-dir`, or one of the two ONNX
  models gets OOM-killed.
- Hindsight's recall is not a semantic index over the case bank: it returns the Kurzarbeit case only for the
  literal word "Kurzarbeit". That is why the ask path uses the curated retriever for cases.
