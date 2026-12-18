"""HTTP API. Thin: validation, orchestration, and honest error surfaces."""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import PROJECT_DIR, masked, read_env_file, settings
from .dataset.loader import load_cases
from .llm import LLMError, LLMUnavailable, probe_key
from .memory.base import MemoryUnavailable
from .memory import get_memory
from .memory.answer_context import excerpt_for_answer, pick_refs
from .pipeline import Pipeline
from .retrieval import STOPWORDS, retrieve
from .schemas import (Analysis, EvidenceLabel, NewInformation, OutcomeReport, ReviseRequest, Scenario,
                      ScenarioCreate, Situation)
from .store import Store

app = FastAPI(title="Decision Intelligence", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

store = Store()
pipeline = Pipeline(store)

# A missing or rejected model key used to surface only as a 503 in a Band room, minutes later. Say it
# at boot instead. This runs in the startup hook rather than at import: the offline suite imports this
# module on a runner with no key and no .env, and a hard exit there would fail every test.
_MODEL_KEY_VAR = "GEMINI_API_KEY" if settings.llm_provider == "gemini" else "GROQ_API_KEY"


@app.on_event("startup")
def _check_model_key() -> None:
    """Refuse to serve a stack whose model key is missing or rejected, and say which key it is."""
    if not settings.llm_configured:
        _missing = (f"LLM_PROVIDER={settings.llm_provider} needs {_MODEL_KEY_VAR}, and it is empty in "
                    f"{PROJECT_DIR / '.env'}")
        if settings.memory_backend == "dev":
            print(f"warning: {_missing}. The recorded run and the memory panel still work; a live "
                  f"analysis will answer 503 until it is set.", file=sys.stderr)
            return
        print(f"\nCANNOT START: {_missing}.\n"
              f"Add this line to {PROJECT_DIR / '.env'} and start the backend again:\n\n"
              f"    {_MODEL_KEY_VAR}=\n", file=sys.stderr)
        raise SystemExit(1)

    _file_values = read_env_file(PROJECT_DIR / ".env")
    _file_key = (_file_values.get(_MODEL_KEY_VAR) or "").strip()
    if _file_key and _file_key != settings.llm_key:
        print(f"warning: the {_MODEL_KEY_VAR} in use ({masked(settings.llm_key)}) is not the one in "
              f".env ({masked(_file_key)}): an exported {_MODEL_KEY_VAR} in this shell wins over the "
              f"file. Unset it, or fix it, so there is only one key.", file=sys.stderr)
    verdict, detail = probe_key(settings.llm_provider, settings.llm_key,
                                settings.llm_model or "gemini-3.5-flash-lite")
    if verdict == "rejected":
        print(f"\nCANNOT START: the {settings.llm_provider} key in use ({masked(settings.llm_key)}) is "
              f"rejected by the provider ({detail}).\n"
              f"Create a key at https://aistudio.google.com/apikey and put it in "
              f"{PROJECT_DIR / '.env'} as {_MODEL_KEY_VAR}=<key>, then start the backend again.\n",
              file=sys.stderr)
        raise SystemExit(1)
    if verdict == "ok":
        print(f"model key {masked(settings.llm_key)} accepted by {settings.llm_provider}", file=sys.stderr)
    else:
        print(f"warning: could not verify the model key ({detail}); carrying on", file=sys.stderr)


_locks: dict[str, asyncio.Lock] = {}


def _lock(scenario_id: str) -> asyncio.Lock:
    return _locks.setdefault(scenario_id, asyncio.Lock())


def running_commit() -> str:
    """The commit the running process was started from, so a stale backend is visible, not guessed.

    A process started before a pull answers with the old code and there is no way to tell from outside:
    this endpoint is that way.
    """
    try:
        out = subprocess.run(["git", "-C", str(PROJECT_DIR), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


@app.get("/api/health")
async def health():
    backend, state = get_memory()
    model = ""
    llm_ok = settings.llm_configured
    if llm_ok:
        try:
            model = await pipeline.llm.resolve_model()
        except LLMUnavailable as exc:
            llm_ok, model = False, str(exc)[:160]
    state = dict(state)
    # the state captured at startup is a memory, not a fact: probe the backend on every call so a
    # Hindsight that has died since boot is reported as down instead of showing stale "reachable".
    if state.get("backend") == "hindsight" and hasattr(backend, "ahealth"):
        try:
            state.update(await backend.ahealth())
            state["probe"] = "live"
        except Exception as exc:  # noqa: BLE001 - the probe's own failure is the report
            state["reachable"] = False
            state["error"] = str(exc)[:200]
            state["probe"] = "live"
    state["authenticated"] = bool(settings.hindsight_api_key)
    state["base_url"] = settings.hindsight_base_url
    return {"llm": {"configured": llm_ok, "provider": settings.llm_provider, "model": model},
            "memory": state, "cases": len(load_cases()), "memory_events": store.ingested_count(),
            "commit": running_commit()}


@app.get("/api/cases")
async def cases():
    return [case.model_dump() for case in load_cases()]


MAX_FIELD = 8000


@app.post("/api/scenarios", response_model=Scenario)
async def create_scenario(payload: ScenarioCreate):
    for name in ("title", "decision", "context"):
        value = (getattr(payload, name) or "").strip()
        if len(value) < 3:
            raise HTTPException(422, f"the {name} is empty: say a little more, at least three characters")
        if len(value) > MAX_FIELD:
            raise HTTPException(422, f"the {name} is {len(value)} characters; the limit is {MAX_FIELD}, so shorten it and try again")
    return store.create_scenario(payload.title, payload.decision, payload.context)


@app.get("/api/scenarios", response_model=list[Scenario])
async def list_scenarios():
    return store.list_scenarios()


@app.get("/api/scenarios/{scenario_id}", response_model=Scenario)
async def get_scenario(scenario_id: str):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    return scenario


@app.post("/api/scenarios/{scenario_id}/analyse", response_model=Analysis)
async def analyse(scenario_id: str):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    async with _lock(scenario_id):
        try:
            # a second plain analysis is a new version, not a duplicate of version 1
            return await pipeline.analyse(scenario, prior=store.latest_analysis(scenario_id))
        except LLMUnavailable as exc:
            raise HTTPException(503, f"model unavailable: {exc}") from exc
        except LLMError as exc:
            raise HTTPException(502, f"reasoning stage failed: {exc}") from exc


@app.post("/api/scenarios/{scenario_id}/revise", response_model=Analysis)
async def revise(scenario_id: str, payload: ReviseRequest):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    prior = store.latest_analysis(scenario_id)
    if not prior:
        raise HTTPException(409, "analyse the scenario before adding new information")
    async with _lock(scenario_id):
        try:
            return await pipeline.analyse(
                scenario,
                new_info=[NewInformation(text=payload.new_information, label=payload.label)],
                prior=prior,
            )
        except LLMUnavailable as exc:
            raise HTTPException(503, f"model unavailable: {exc}") from exc
        except LLMError as exc:
            raise HTTPException(502, f"reasoning stage failed: {exc}") from exc


class AblateRequest(BaseModel):
    new_information: str
    label: EvidenceLabel = EvidenceLabel.HYPOTHETICAL


@app.post("/api/scenarios/{scenario_id}/ablate")
async def ablate(scenario_id: str, payload: AblateRequest):
    """The same scenario and the same constraint, with the case and lesson banks switched off.

    A real ablation, not a mocked answer: no case is retrieved and no bank is queried, so the
    comparison against the memory-on run is the model's own difference, not ours.
    """
    scenario = store.get_scenario(scenario_id)
    if scenario is None:
        raise HTTPException(404, "no such scenario")
    async with _lock(scenario_id):
        prior = store.latest_analysis(scenario_id)
        try:
            analysis = await pipeline.analyse(
                scenario, new_info=[NewInformation(text=payload.new_information, label=payload.label)],
                prior=prior, memory_off=True)
        except (LLMError, LLMUnavailable) as exc:
            raise HTTPException(503, f"the ablation could not run: {str(exc)[:200]}")
        store.save_analysis(analysis)
    return analysis


@app.get("/api/scenarios/{scenario_id}/analyses", response_model=list[Analysis])
async def analyses(scenario_id: str):
    return store.analysis_versions(scenario_id)


@app.post("/api/scenarios/{scenario_id}/outcome")
async def report_outcome(scenario_id: str, payload: OutcomeReport):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    latest = store.latest_analysis(scenario_id)
    if not latest:
        raise HTTPException(409, "no analysis to attach an outcome to")
    outcome_id = store.record_outcome(scenario_id, latest.analysis_id, payload.outcome, payload.verified,
                                      payload.source, payload.observed_at)
    memory_id = None
    memory_ids: list[str] = []
    guidance = ""
    guidance_id = ""
    reason = ""
    if payload.verified:
        try:
            retained = await pipeline.remember_lesson(
                scenario_id, payload.outcome, payload.source,
                analysis_id=latest.analysis_id, outcome_id=outcome_id,
                subject=f"{scenario.title}: {scenario.decision}")
            memory_id = retained["document_id"]
            memory_ids = retained["memory_ids"]
            guidance = retained.get("guidance", "")
            guidance_id = retained.get("guidance_id", "")
            if guidance and guidance_id:
                # the domain this reflection was learned from, so it is only carried into a decision of the
                # same kind rather than into whatever analysis runs next
                learned_domain = latest.cases[0].domain if latest.cases else ""
                store.record_guidance(guidance_id, scenario_id, guidance, learned_domain)
            store.attach_outcome_memory(outcome_id, memory_id)
        except MemoryUnavailable as exc:
            reason = str(exc)
    if not payload.verified:
        return {"outcome_id": outcome_id, "memory_id": None, "learned": False,
                "guidance": "", "guidance_id": "",
                "note": "Stored as an unverified outcome. It is not written to memory until a source is added and it is marked verified."}
    return {"outcome_id": outcome_id, "memory_id": memory_id, "memory_ids": memory_ids,
            "learned": bool(memory_id), "guidance": guidance, "guidance_id": guidance_id,
            "note": (f"Verified outcome retained in the lessons bank as {memory_id}"
                     + (f" (Hindsight memories {', '.join(memory_ids)})" if memory_ids else "")) if memory_id
            else ("Stored, but not learned from: " + reason)}


@app.get("/api/scenarios/{scenario_id}/outcomes")
async def outcomes(scenario_id: str):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    return [{"outcome_id": o["id"], **o} for o in store.list_outcomes(scenario_id)]


class MemoryNote(BaseModel):
    text: str
    session_id: str | None = None


class MemoryAsk(BaseModel):
    question: str


# how much of each bank to pull before the local re-rank picks from it
RECALL_TOKENS = 4000


def locally_matched_cases(question: str, limit: int = 2) -> list[str]:
    """The case ids the app's own retriever picks for this question.

    The curated case base is the product's retrieval; Hindsight holds the same documents but answers a
    recall with whatever shares its entities, which for a plainly worded question can be nothing relevant.
    """
    try:
        matches = retrieve(load_cases(), decision_text=question,
                           situation=Situation(summary=question), mechanisms=[], limit=limit)
    except Exception:
        return []
    return [m.case_id for m in matches]


def keyword_search_query(question: str) -> str:
    """The question's own content words, for a second recall pass.

    "Should we subsidise short-time work so firms keep skilled staff through a downturn?" is a sentence;
    Hindsight answers sentences well but missed the Kurzarbeit case for it, while the bare word found it.
    Asking both ways and merging the candidates is what makes the answer independent of phrasing.
    """
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9-]+", (question or "").lower()) if w not in STOPWORDS]
    return " ".join(words[:12])


def answer_from_memory(question: str, refs: list, llm_text):
    """Return a refusal when nothing was recalled, so the model is never asked to fill a gap.

    A wrong fact invented here would be read as memory, which is the one thing this panel must not do.
    """
    if refs:
        return None
    return {"answer": None, "refs": [], "note": "I have nothing stored about that yet. Add it above and ask again."}


def _notes_bank() -> str:
    return f"{settings.hindsight_bank_prefix or 'decision-intel'}-notes"


async def _retain(bank: str, content: str, context: str, document_id: str, metadata: dict[str, str]) -> None:
    """Chunks mode: the memory service stores the sentence as written, with no model call."""
    memory, _state = get_memory()
    retain = getattr(memory, "aretain", None)
    kwargs = dict(bank_id=bank, content=content, context=context, document_id=document_id,
                  metadata=metadata, tags=["user-note"], timestamp=metadata.get("recorded_at"))
    if retain:
        await retain(**kwargs)
    else:
        await asyncio.to_thread(memory.retain, **kwargs)


@app.post("/api/memory/note")
async def memory_note(payload: MemoryNote):
    """Store a fact the user typed, immediately, and hand back a receipt."""
    text = payload.text.strip()
    if len(text) < 3:
        raise HTTPException(422, "say a little more than that")
    recorded_at = datetime.now(timezone.utc).isoformat()
    document_id = f"note:{uuid4()}"
    session_id = (payload.session_id or "unlabelled")[:64]
    bank = _notes_bank()
    try:
        await _retain(bank, text, "A fact or condition the user typed about their own situation.",
                      document_id, {"source": "typed by you", "recorded_at": recorded_at,
                                    "document_id": document_id, "session_id": session_id})
    except Exception as exc:  # a memory failure must not take the other panels down
        raise HTTPException(503, f"the memory service did not accept that: {str(exc)[:200]}")
    return {"stored": True, "bank": bank, "document_id": document_id, "recorded_at": recorded_at,
            "session_id": session_id, "text": text}


@app.get("/api/memory/notes")
async def memory_notes(limit: int = 100):
    """Everything typed into the notes bank, oldest first, with its time and session. Read-only."""
    memory, state = get_memory()
    bank = _notes_bank()
    items: list[dict] = []
    try:
        lister = getattr(memory, "amemories", None)
        raw = await (lister(bank_id=bank, limit=limit) if lister else asyncio.to_thread(memory.memories, bank_id=bank, limit=limit))
        items = list(raw or [])
    except Exception as exc:
        raise HTTPException(503, f"the memory service did not return the list: {str(exc)[:200]}")
    notes = []
    for item in items:
        md = item.get("metadata") or {}
        if not str(md.get("document_id", "")).startswith("note:"):
            continue
        notes.append({"memory_id": str(item.get("id") or ""), "text": str(item.get("text") or ""),
                      "recorded_at": md.get("recorded_at") or "", "session_id": md.get("session_id") or "unlabelled"})
    notes.sort(key=lambda n: n["recorded_at"])
    return {"backend": state, "count": len(notes), "notes": notes[:limit]}


@app.post("/api/memory/ask")
async def memory_ask(payload: MemoryAsk):
    """One model call, answered only from recalled memory, with the ids and the sentences cited."""
    question = payload.question.strip()
    if len(question) < 3:
        raise HTTPException(422, "ask a question")
    memory, state = get_memory()
    refs = []
    by_bank: dict[str, list] = {}
    banks = (("notes", _notes_bank()), ("lessons", pipeline.bank_lessons),
             ("cases", pipeline.bank_cases), ("scenarios", pipeline.bank_scenarios))
    keyword_query = keyword_search_query(question)
    for name, bank in banks:
        try:
            recall = getattr(memory, "arecall", None)

            async def ask(query: str) -> list:
                # wider than the slots need: Hindsight's own order inside a bank is compressed enough to
                # put the right case tenth, so the local re-rank needs the whole candidate set to choose
                if recall:
                    return await recall(bank_id=bank, query=query, max_tokens=RECALL_TOKENS)
                return await asyncio.to_thread(memory.recall, bank_id=bank, query=query,
                                               max_tokens=RECALL_TOKENS)

            got = list(await ask(question))
            if name == "cases":
                # Hindsight's recall over the case bank is not a semantic index: it returns the Kurzarbeit
                # case only for the literal word "Kurzarbeit", and returns unrelated cases for "short-time
                # work". The curated case index in this app is a real retriever over the same 68 documents,
                # so the cases it picks are fetched from the bank by their own id and added to the candidates.
                for case_id in locally_matched_cases(question):
                    try:
                        got.extend(await ask(case_id))
                    except Exception:
                        continue
            # a question is not a search query: Hindsight answers the sentence well and can miss the
            # document a keyword search finds, so the salient words are asked separately and the two
            # candidate sets are merged before the local re-rank picks from them
            if keyword_query and keyword_query != question.lower():
                try:
                    got.extend(await ask(keyword_query))
                except Exception:
                    pass
            seen_ids = set()
            unique = []
            for ref in got:
                key = str(getattr(ref, "memory_id", "") or "")
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                unique.append(ref)
            by_bank[name] = unique
        except Exception:
            continue
    # each bank's own ranking against the question, never one merged list: the banks are not on one
    # score scale, and Hindsight's order inside a bank is compressed enough to put the right case tenth
    refs = pick_refs(by_bank, query=question)
    empty = answer_from_memory(question, refs, None)
    if empty is not None:
        return empty
    brief = "\n".join(f"[{r.memory_id}] ({r.source}) {excerpt_for_answer(r.text)}" for r in refs)
    try:
        answer, meta = await asyncio.wait_for(
            pipeline.llm.text(stage="memory-answer",
                              system=("Answer only from the memory excerpts given. If they do not contain the answer, say so "
                                      "in one sentence. Two sentences at most, then cite the memory ids you used in brackets."),
                              user=f"QUESTION: {question}\n\nMEMORY:\n{brief}", max_tokens=320, budget_s=75),
            timeout=90)
    except asyncio.TimeoutError:
        raise HTTPException(504, "the model did not answer within 90 seconds; the memory service is fine, the answer call is not")
    except (LLMError, LLMUnavailable) as exc:
        raise HTTPException(503, f"the answer call failed: {str(exc)[:200]}")
    return {"answer": answer.strip(), "provider": meta.provider, "latency_ms": meta.latency_ms,
            "refs": [r.model_dump() for r in refs], "backend": state}


@app.get("/api/memory/search")
async def memory_search(q: str, limit: int = 8):
    memory, state = get_memory()
    by_bank: dict[str, list] = {}
    for name, bank in (("lessons", pipeline.bank_lessons), ("cases", pipeline.bank_cases),
                       ("scenarios", pipeline.bank_scenarios)):
        try:
            by_bank[name] = await asyncio.to_thread(memory.recall, bank_id=bank, query=q, max_tokens=1500)
        except Exception:
            continue
    refs = pick_refs(by_bank, slots=(('lessons', 3), ('cases', 3), ('scenarios', 3)), limit=limit, query=q)
    return {"backend": state, "results": [r.model_dump() for r in refs]}


DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/{path:path}")
async def spa(path: str):
    """Serve the built frontend if it exists, checked per request so building after start works."""
    index = DIST / "index.html"
    if not index.exists():
        raise HTTPException(404, "frontend not built yet: run `npm run build` in frontend/, then reload")
    if path:
        candidate = (DIST / path).resolve()
        if str(candidate).startswith(str(DIST.resolve())) and candidate.is_file():
            return FileResponse(candidate)
    return FileResponse(index)
