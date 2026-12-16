"""HTTP API. Thin: validation, orchestration, and honest error surfaces."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .dataset.loader import load_cases
from .llm import LLMError, LLMUnavailable
from .memory.base import MemoryUnavailable
from .memory import get_memory
from .pipeline import Pipeline
from .schemas import Analysis, NewInformation, OutcomeReport, ReviseRequest, Scenario, ScenarioCreate
from .store import Store

app = FastAPI(title="Decision Intelligence", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

store = Store()
pipeline = Pipeline(store)
_locks: dict[str, asyncio.Lock] = {}


def _lock(scenario_id: str) -> asyncio.Lock:
    return _locks.setdefault(scenario_id, asyncio.Lock())


@app.get("/api/health")
async def health():
    _, state = get_memory()
    model = ""
    llm_ok = settings.llm_configured
    if llm_ok:
        try:
            model = await pipeline.llm.resolve_model()
        except LLMUnavailable as exc:
            llm_ok, model = False, str(exc)[:160]
    state = dict(state)
    state["authenticated"] = bool(settings.hindsight_api_key)
    state["base_url"] = settings.hindsight_base_url
    return {"llm": {"configured": llm_ok, "provider": settings.llm_provider, "model": model},
            "memory": state, "cases": len(load_cases()), "memory_events": store.ingested_count()}


@app.get("/api/cases")
async def cases():
    return [case.model_dump() for case in load_cases()]


@app.post("/api/scenarios", response_model=Scenario)
async def create_scenario(payload: ScenarioCreate):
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
    reason = ""
    if payload.verified:
        try:
            retained = await pipeline.remember_lesson(
                scenario_id, payload.outcome, payload.source,
                analysis_id=latest.analysis_id, outcome_id=outcome_id,
                subject=f"{scenario.title}: {scenario.decision}")
            memory_id = retained["document_id"]
            memory_ids = retained["memory_ids"]
            store.attach_outcome_memory(outcome_id, memory_id)
        except MemoryUnavailable as exc:
            reason = str(exc)
    if not payload.verified:
        return {"outcome_id": outcome_id, "memory_id": None, "learned": False,
                "note": "Stored as an unverified outcome. It is not written to memory until a source is added and it is marked verified."}
    return {"outcome_id": outcome_id, "memory_id": memory_id, "memory_ids": memory_ids,
            "learned": bool(memory_id),
            "note": (f"Verified outcome retained in the lessons bank as {memory_id}"
                     + (f" (Hindsight memories {', '.join(memory_ids)})" if memory_ids else "")) if memory_id
            else ("Stored, but not learned from: " + reason)}


@app.get("/api/scenarios/{scenario_id}/outcomes")
async def outcomes(scenario_id: str):
    scenario = store.get_scenario(scenario_id)
    if not scenario:
        raise HTTPException(404, "scenario not found")
    return [{"outcome_id": o["id"], **o} for o in store.list_outcomes(scenario_id)]


@app.get("/api/memory/search")
async def memory_search(q: str, limit: int = 8):
    memory, state = get_memory()
    banks = [pipeline.bank_lessons, pipeline.bank_cases, pipeline.bank_scenarios]
    refs = []
    for bank in banks:
        try:
            refs.extend(await asyncio.to_thread(memory.recall, bank_id=bank, query=q, max_tokens=1500))
        except Exception:
            continue
    refs.sort(key=lambda r: r.score, reverse=True)
    return {"backend": state, "results": [r.model_dump() for r in refs[:limit]]}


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
