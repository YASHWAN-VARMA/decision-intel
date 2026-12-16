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
            return await pipeline.analyse(scenario)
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
    outcome_id = store.record_outcome(scenario_id, latest.analysis_id, payload.outcome, payload.verified, payload.source)
    if payload.verified:
        await pipeline.remember_lesson(scenario_id, payload.outcome, payload.source or "user-reported verified outcome")
    return {"outcome_id": outcome_id, "learned": bool(payload.verified),
            "note": "Verified outcomes are written to memory as lessons; unverified ones are stored but not learned from."}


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
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        candidate = DIST / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")
