# Build state (16 Dec 2026, 12:02 IST)

## Working
- Python 3.12 venv at .venv (Hindsight's server needs 3.11+). Backend deps installed.
- Groq key in .env (600, gitignored). Live API verified: gpt-oss-20b and gpt-oss-120b both answer.
- 20 curated cases in backend/app/dataset/cases.jsonl, sourced, evidence-graded.
- Modules written and importing: schemas, config, llm, retrieval, store, memory/{base,hindsight_backend,dev_backend}, pipeline, main.
- Deterministic retrieval works (mechanism-first scoring).
- LLM stages 1-2 verified producing valid objects on a live call.

## Open, in order
1. Per-stage token budgets: understand/impact prompts produce large objects; max_tokens 3000 needed for those two,
   1200 for the rest. Groq's json_object mode fails on gpt-oss, so JSON is instructed in the prompt (works) and
   parsed defensively; keep the repair retry but make it cheap.
2. Rate limits: this key throttles at a few thousand tokens/minute. Trim prompts (case briefs are the bulk),
   and serialise stages with a small delay.
3. Hindsight server: `uv pip install hindsight-api-slim` (with [local-onnx,embedded-db] + flashrank) never finished
   inside a 115s window across 4 attempts; deps are cached so each attempt gets further. Then:
   HINDSIGHT_API_LLM_PROVIDER=groq, HINDSIGHT_API_LLM_API_KEY=<.env key>, HINDSIGHT_API_LLM_MODEL=openai/gpt-oss-20b,
   HINDSIGHT_API_EMBEDDINGS_PROVIDER=onnx, HINDSIGHT_API_RERANKER_PROVIDER=onnx, then `hindsight-api`.
   memory/__init__ falls back to a clearly labelled dev adapter until then.
4. Frontend (React+TS+Vite, three panels) not started: workspace, evidence, prediction evolution.
5. Evaluation suite (7 test types) not written.
6. Push to YASHWAN-VARMA/decision-intel (private, empty), confirm default branch.

## Next run, first actions
1. Test the impact stage with max_tokens=4000 (already applied). If still truncated, set LLM_MODEL to a non-reasoning model on the key (qwen/qwen3.8-27b is listed; verify it emits JSON) or split impact into two calls (impacts, then branches).
2. Then run one full analysis and capture the real output.

## Update 12:41 IST
- Hindsight is LIVE: http://127.0.0.1:8888, api 1.3.2, /health healthy. Started by the bring-up script (uv + hindsight-api-slim==1.3.2,
  embedded pg0, onnx embeddings, rrf reranker). It survives across bash calls.
- Memory adapter verified against it: ensure_bank -> retain (document_id=case:<id>, tags) -> recall returned real memory ids,
  scores (scores.final), source metadata. Bank names: decision-intel-cases, decision-intel-lessons, decision-intel-scenarios.
- Provider layer now supports Gemini: LLM_PROVIDER=gemini + GEMINI_API_KEY, base https://generativelanguage.googleapis.com/v1beta/openai,
  model resolved from /models (prefers gemini-2.5-flash). Groq stays as fallback (LLM_PROVIDER=groq).
- Why Groq cannot host the full analysis: 8k tokens/minute on this key. One Hindsight retain costs ~3.3k tokens for extraction,
  and three reasoning stages add ~5k. Gemini is needed for the pipeline to run with memory on.
- reflect does not work on Groq (two ~4.2k calls inside one minute). Use retain + recall on the critical path.
