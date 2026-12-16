# Praxis — adaptive decision intelligence

Given a decision and the circumstances around it, Praxis predicts what people and institutions will do,
what the consequences are likely to be for each group, and it changes that prediction when new
information arrives. Memory is the spine: every analysis is retrieved memory plus new evidence, and the
evolution view names the exact Hindsight memory that moved the call.

## What is actually implemented

- **Curated case base** — 20 documented decisions with sources, documented outcomes, success and failure
  factors, transferable mechanisms, limits on transfer, and an evidence-quality grade
  (`backend/app/dataset/cases.jsonl`). Add a case by appending one JSON line.
- **Mechanism-first retrieval** (`retrieval.py`) — cases are matched on shared causal mechanisms, keyword
  overlap, dimension overlap and evidence quality. The score breakdown and the reasons are shown in the UI.
- **Three-call reasoning pipeline** (`pipeline.py`) — read the situation and decision; analyse comparable
  cases and derive adaptations; predict impacts and branches. A fourth call explains a revision. The model
  does language work only: retrieval, scoring, revision arithmetic and memory-id validation are Python.
- **Typed contracts everywhere** (`schemas.py`) — every stage is validated against a Pydantic model, with a
  tolerant coercion layer because models drift. Every claim carries a label: verified, user_claim,
  hypothetical, hypothesis, inference.
- **Hindsight memory** (`memory/hindsight_backend.py`) — banks `decision-intel-cases`, `-lessons`,
  `-scenarios`. Cases are retained as documents, predictions retained per analysis, verified outcomes
  retained as lessons. Recall is balanced across banks so case evidence is not crowded out.
- **Degradation that is visible** — a stage that fails is marked `degraded` (or `error`) in the run trace
  with its reason and timing, and the analysis continues with a labelled fallback. Nothing pretends.
- **Three panels** (React 19 + TypeScript + Vite): workspace with new-information injection, evidence with
  why each case was selected and what transfers, prediction evolution with the memory behind each change.

## Run it from a clean checkout

Prerequisites: Python 3.11+ (Hindsight's server needs it), Node 20+, and `uv`.

```bash
# 1. Hindsight (persistent memory), embedded Postgres, no Docker
uv python install 3.13
uv venv --python 3.13 .hindsight-venv
uv pip install --python .hindsight-venv/bin/python "hindsight-api-slim[embedded-db,local-onnx]==1.3.2"
# The extras above (embedded-db, local-onnx) carry the whole dependency set. If the install is
# interrupted, the venv looks installed but the server dies on a missing import (frozenlist, numpy,
# asyncpg, ...): re-run the line and wait for it to finish. Verified 2026-12-16: clean install,
# boot in ~12-20s, first start runs migrations, /health 200, /v1/version 1.3.2.
cat > .hindsight.env <<'ENV'
HINDSIGHT_API_LLM_PROVIDER=gemini
HINDSIGHT_API_LLM_MODEL=gemini-3.5-flash-lite
HINDSIGHT_API_LLM_API_KEY=your-key
HINDSIGHT_API_EMBEDDINGS_PROVIDER=onnx
HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID=intfloat/multilingual-e5-small
HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS=384
HINDSIGHT_API_RERANKER_PROVIDER=rrf
HINDSIGHT_API_DATABASE_URL=pg0
HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false
ENV
set -a && . ./.hindsight.env && set +a
.hindsight-venv/bin/hindsight-api &          # http://localhost:8888, first start runs migrations (~25s)

# 2. Backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python fastapi "uvicorn[standard]" pydantic httpx python-dotenv
cat > .env <<'ENV'
LLM_PROVIDER=gemini
LLM_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=your-key
MEMORY_BACKEND=hindsight
HINDSIGHT_BASE_URL=http://127.0.0.1:8888
ENV
.venv/bin/uvicorn app.main:app --port 8010 --app-dir backend

# 3. Frontend (dev)
cd frontend && npm install && npm run dev     # http://localhost:5173
# or build it into the API: npm run build, then open http://localhost:8010

# 4. Evaluation suite
.venv/bin/python -m app.evaluation --quick      # from backend/
```

`?demo=1` on the app URL runs one analysis automatically; `?demo=2` also adds the new information and
produces the revision, so a screenshot or a rehearsal lands on a populated screen.

## Configuration

| Variable | Meaning |
| --- | --- |
| `LLM_PROVIDER` | `gemini` (default) or `groq`; both use an OpenAI-compatible endpoint |
| `LLM_MODEL` | resolved from the provider's model list when possible, else this value |
| `GEMINI_API_KEY` / `GROQ_API_KEY` | provider credentials; the server keeps its own copy |
| `MEMORY_BACKEND` | `hindsight` or `dev` (the labelled development adapter) |
| `HINDSIGHT_BASE_URL` | default `http://127.0.0.1:8888` |
| `DB_PATH` | SQLite file for scenarios, analysis versions, outcomes |

## Honest status

- Working: case base, retrieval, three-call pipeline, revisions with memory attribution, Hindsight
  retain/recall, the three panels, `/api/health` reporting the live provider and memory backend.
- `reflect` is implemented against the documented endpoint but is not on the critical path.
- The evaluation suite covers the seven test types but is a development harness, not a published benchmark.
- Not built: authentication, multi-user isolation, and streaming progress (the UI shows a busy state, then
  the finished analysis).
- Retrieval still produces the occasional weak analogy: a case can enter on one rare shared mechanism with
  no lexical support (e.g. Wells Fargo for a cordon charge via `measurement-gaming`). The score breakdown and
  the shared mechanisms are shown so the weak link is visible, but there is no manual relevance veto yet.
- The case base cites 20 documented decisions from 32 sources, 29 of them with a link that was checked to
  resolve on 2026-12-16. The remaining three are books or regulator documents cited by title.
- The evaluation harness asserts on observable behaviour, and several of its assertions are weak by design
  (a confidence change counts as "the prediction moved"). It is a smoke test, not a benchmark.
