"""The reasoning pipeline: six typed stages, each testable on its own.

Stage order follows the spec's workflow. Deterministic work (retrieval, scoring, revision
arithmetic, memory-id validation) stays in Python; the model does language understanding
and synthesis only, and every stage's output is schema-checked.
"""
from __future__ import annotations

import logging
import os

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .config import settings
from .dataset.loader import case_by_id, load_cases
from .llm import LLM, LLMError, LLMUnavailable
from .memory.base import MemoryUnavailable
from .memory import get_memory
from .retrieval import retrieve, tokens
from .schemas import (
    Loose,
    EvidenceLabel,
    Adaptation, Analysis, CaseAnalysis, CaseMatch, ContextDifference, Decision, Dimension,
    ImpactItem, Mechanism, MemoryAttribution, MemoryRef, NewInformation, Prediction, Revision,
    ScenarioBranch, Situation, StageTrace,
)
from .store import Store

DIMENSIONS = "psychological, cultural, economic, material_geographic, political_institutional, historical"

STAGE_TIMEOUT_S = 200.0

# One sentence per weight, and the reason each is the size it is. The score is normalised over the
# components that apply to the run, so these are shares of the evidence that exists, not of a fixed set.
logger = logging.getLogger(__name__)

# reflection is useful but slow; a recorded outcome must return without waiting on it
REFLECT_TIMEOUT_S = float(os.getenv("REFLECT_TIMEOUT_S", "45"))

GUIDANCE_PREFIX = "Guidance drawn from recorded outcomes:"


def _guidance_block(text: str) -> str:
    """The reflection's guidance as its own instruction block, or nothing when there is none."""
    if not text.strip():
        return ""
    return (f"GUIDANCE FROM EARLIER RECORDED OUTCOMES (an instruction distilled from outcomes already "
            f"recorded, not a case and not evidence; follow it where it applies, do not cite it as a "
            f"source):\n{text.strip()}\n\n")


WEIGHTS = {
    "verified_claims": 0.20,          # a claim checked against a cited case is the strongest evidence there is
    "case_support": 0.20,             # the retrieved precedents are what the call actually rests on
    "verified_lessons": 0.14,         # a lesson from a recorded outcome is the only feedback signal available
    "case_vs_current_direction": 0.12,  # whether those precedents favour or undermine this decision
    "new_unverified_information": 0.10,  # a constraint that arrived unverified should lower the number
    "unverified_claims": 0.08,        # the share of claims resting on assertion rather than a source
    "unresolved_items": 0.08,         # open assumptions and missing information make the answer less usable
    "dimension_coverage": 0.08,       # how much of the situation is actually characterised
    "inference_claims": 0.00,         # reported for transparency; it is the complement of the claim split
}  # one paced call plus a 429 wait must fit; the LLM gives up at 150s

SYSTEM = """You are the reasoning engine of an adaptive decision intelligence system used by analysts.
Rules you never break:
- Never assume the same decision produces the same outcome in different circumstances.
- Never treat historical similarity as contextual similarity.
- Never invent facts, sources, statistics or probabilities. If a fact is not in the material you were given, say it is unknown.
- Label claims: verified (present in a cited source you were given), user_claim, hypothetical, hypothesis, inference.
- Separate essential conditions from incidental ones, and say which lessons transfer and which do not.
- Prefer qualitative likelihood over invented probabilities.
- Be terse and concrete. No preamble, no filler. Return JSON only."""


class UnderstandOut(Loose):
    situation: Situation
    decision: Decision
    mechanisms: list[Mechanism] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class TransferOut(Loose):
    case_analyses: list[CaseAnalysis] = Field(default_factory=list)
    differences: list[ContextDifference] = Field(default_factory=list)
    adaptations: list[Adaptation] = Field(default_factory=list)


class ImpactOut(Loose):
    behavioural_response: str
    impacts: list[ImpactItem] = Field(default_factory=list)
    branches: list[ScenarioBranch] = Field(default_factory=list)
    confidence: float = Field(0.5, ge=0, le=1)
    confidence_note: str = ""
    uncertainty_notes: list[str] = Field(default_factory=list)
    what_would_change: list[str] = Field(default_factory=list)


class RevisionOut(Loose):
    @field_validator("recommendation_status", mode="before")
    @classmethod
    def _status(cls, value):
        text = str(value).lower()
        if "revers" in text or "abandon" in text or "withdraw" in text:
            return "reversed"
        if "adapt" in text or "modif" in text or "adjust" in text or "restructur" in text:
            return "needs_adaptation"
        if "hold" in text or "stand" in text or "maintain" in text or "unchanged" in text:
            return "holds"
        return "needs_adaptation"

    @field_validator("likelihood_shifts", mode="before")
    @classmethod
    def _shifts(cls, value):
        if isinstance(value, list):
            return [item if isinstance(item, dict) else {"change": str(item)} for item in value]
        return value

    changed_assumptions: list[str] = Field(default_factory=list)
    dereanked_cases: list[str] = Field(default_factory=list)
    promoted_cases: list[str] = Field(default_factory=list)
    likelihood_shifts: list[dict[str, str]] = Field(default_factory=list)
    groups_affected_differently: list[str] = Field(default_factory=list)
    recommendation_status: Literal["holds", "needs_adaptation", "reversed"] = "holds"
    recommendation_note: str = ""
    memory_attributions: list[MemoryAttribution] = Field(default_factory=list)
    what_did_not_change: list[str] = Field(default_factory=list)
    narrative: str = ""


def _case_brief(case) -> str:
    return (
        f"[{case.case_id}] {case.title} ({case.location}, {case.period}; {case.domain}). "
        f"Decision: {case.decision} "
        f"Outcomes: {case.documented_outcomes[0] if case.documented_outcomes else ''} "
        f"Worked because: {case.success_factors[0] if case.success_factors else ''} "
        f"Failed because: {case.failure_factors[0] if case.failure_factors else ''} "
        f"Mechanisms: {', '.join(case.mechanisms)}. "
        f"Transfer limits: {case.contextual_limitations[0] if case.contextual_limitations else ''}. "
        f"Evidence: {case.evidence_quality}."
    )


def _memory_brief(refs: list[MemoryRef]) -> str:
    if not refs:
        return "No prior memories were retrieved for this scenario."
    lines = []
    for ref in refs:
        lines.append(f"[{ref.memory_id}] ({ref.backend}/{ref.kind}, score {ref.score:.2f}) {ref.text[:400]}")
    return "\n".join(lines)


def case_document(case) -> str:
    """The text retained for one case. Kept in one place so the analysis path and the bulk
    ingest script cannot drift apart."""
    return (
        f"Historical case {case.case_id}: {case.title} ({case.location}, {case.period}).\n"
        f"Context: {case.context}\nDecision: {case.decision}\nObjectives: {'; '.join(case.objectives)}\n"
        f"Documented outcomes: {'; '.join(case.documented_outcomes)}\n"
        f"Success factors: {'; '.join(case.success_factors)}\nFailure factors: {'; '.join(case.failure_factors)}\n"
        f"Transferable mechanisms: {'; '.join(case.transferable_mechanisms)}\n"
        f"Limits on transfer: {'; '.join(case.contextual_limitations)}\n"
        f"Evidence quality: {case.evidence_quality}. {case.evidence_note}"
    )


class Pipeline:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.llm = LLM()
        self.memory, self.memory_state = get_memory()
        self.cases = load_cases()
        prefix = settings.hindsight_bank_prefix or "decision-intel"
        self.bank_cases = f"{prefix}-cases"
        self.bank_lessons = f"{prefix}-lessons"
        self.bank_scenarios = f"{prefix}-scenarios"

    # ---------- public ----------
    async def _verified_lessons(self, query: str) -> list[MemoryRef]:
        """The verified outcome lessons themselves, read from the lessons bank, not from a ranking.

        Recall ranks everything in the bank against the question, and a reflection written from a lesson
        can outrank the lesson itself. A verified outcome is the only feedback signal this system has, so
        it is fetched directly: the documents whose text begins "Verified outcome for the decision", the
        ones whose words overlap this decision most, and never more than two.
        """
        list_memories = getattr(self.memory, "amemories", None)
        if list_memories is None:
            return []
        try:
            items = await list_memories(bank_id=self.bank_lessons, limit=100)
        except Exception as exc:  # noqa: BLE001 - the lesson fetch is additive, like recall
            logger.warning("could not read the lessons bank directly: %s", str(exc)[:200])
            return []
        wanted = set(tokens(query))
        scored = []
        for item in items:
            text = str(item.get("text") or "")
            if not text.startswith("Verified outcome for the decision:"):
                continue
            scored.append((len(wanted & set(tokens(text))), str(item.get("id") or ""), text))
        scored.sort(key=lambda row: row[0], reverse=True)
        refs: list[MemoryRef] = []
        for overlap, memory_id, text in scored[:2]:
            if overlap < 3:
                continue
            source = ""
            for line in text.splitlines():
                if line.startswith("Source: "):
                    source = line[len("Source: "):].strip()
                    break
            refs.append(MemoryRef(memory_id=memory_id, backend="hindsight", kind="verified-outcome",
                                  text=text, source=source,
                                  metadata={"verified": "true", "document_id": "outcome:direct"}))
        return refs

    async def analyse(self, scenario, new_info: list[NewInformation] | None = None,
                      prior: Analysis | None = None, memory_off: bool = False) -> Analysis:
        """Three model calls: read, transfer, predict. One more for a revision."""
        started = time.perf_counter()
        stages: list[StageTrace] = []
        version = (prior.version + 1) if prior else 1
        new_info = new_info or []
        extra = "\n".join(f"NEW INFORMATION ({n.label.value}): {n.text}" for n in new_info)

        async def run(name: str, label: str, factory, fallback=None):
            t0 = time.perf_counter()
            try:
                value, meta = await asyncio.wait_for(factory(), timeout=STAGE_TIMEOUT_S)
                stages.append(StageTrace(stage=name, label=label, latency_ms=int((time.perf_counter() - t0) * 1000),
                                         retries=int(getattr(meta, "retries", 0) or 0),
                                         provider=str(getattr(meta, "provider", "") or ""),
                                         model=str(getattr(meta, "model", "") or "")))
                return value
            except Exception as exc:
                # A stage that ran out of time and a stage the provider kept refusing are different
                # problems; the trace should say which one happened.
                if isinstance(exc, asyncio.TimeoutError):
                    detail = f"timed out after {STAGE_TIMEOUT_S:.0f}s"
                else:
                    detail = str(exc)[:300] or exc.__class__.__name__
                status = "error" if fallback is None else "degraded"
                stages.append(StageTrace(stage=name, label=label, status=status, detail=detail,
                                         latency_ms=int((time.perf_counter() - t0) * 1000)))
                if fallback is None:
                    raise
                return fallback

        vocab = ", ".join(sorted({m for c in self.cases for m in c.mechanisms}))
        understand = await run("understand", "Reading the situation and the decision",
            # temperature 0: the mechanisms this stage emits decide what evidence the run retrieves, so the
            # same scenario should not retrieve a different case set on a second run.
            lambda: self.llm.json(stage="understand", system=SYSTEM, schema=UnderstandOut, max_tokens=1500, temperature=0.0, user=(
                f"SCENARIO: {scenario.title}\nDECISION: {scenario.decision}\nCONTEXT: {scenario.context}\n{extra}\n\n"
                "Return one JSON object with these keys.\n"
                "situation: {summary (2 sentences), main_effect_bearer (the name of the single actor the decision lands on "
                "hardest, copied exactly from actors), actors (4 to 5 objects, each {name, level: one of individual|household|group|"
                "organization|institution|society, interests[], resources[], constraints[]}), circumstances (a LIST of exactly 6 "
                f"objects, one per dimension in this order: {DIMENSIONS}. Each object is {{\"dimension\": <one of those six exact "
                "names>, \"statement\": <what the material says about that dimension, one sentence>, \"label\": "
                "<verified|user_claim|hypothetical|hypothesis|inference>, \"source\": <where it came from, or null>}), "
                "missing_information (2 real gaps)}\n"
                "decision: {title, description, objective, decision_maker, alternatives_considered[], constraints[]}\n"
                "mechanisms: exactly 3 objects, each {name, description, domain, why_it_matters}; name is a lowercase hyphenated "
                f"slug. Choose names from this vocabulary wherever any of them fits the causal story; coin a new slug only "
                f"when none does, and at most one: {vocab}\n"
                "assumptions: 2 strings.\n"
                "Actor rules: enumerate the parties who bear the cost and the benefit by role, not only the decision-maker and "
                "the institutions. A product or service decision names its customers; an investment or a deal names the "
                "investors and the employees; a tax, a ban or a charge names the households and firms who pay it or are "
                "constrained by it; a reform names the staff who carry it out and the public who receive it. Prefer covering a "
                "party to leaving it out, and never leave the actor list to the decision-maker alone.\n"
                "Label rules: a figure or claim the user supplied is user_claim, never verified. A claim taken from a comparable "
                "case is verified and names that case. Anything you assume is hypothetical; your own conclusions are inference. "
                "Never invent a statistic. Terse, no preamble.")),
            fallback=UnderstandOut(
                situation=Situation(summary=(scenario.decision + " " + scenario.context)[:600],
                                    missing_information=["Situation extraction was degraded; treat the summary as raw input."]),
                decision=Decision(title=scenario.title, description=scenario.decision,
                                  objective="not extracted", decision_maker="not extracted"),
                assumptions=["Situation stage degraded to the raw scenario text."]))

        # Coercion fills missing fields with "", so drop the empties instead of rendering blank lines,
        # and never let "unknown" reach the UI as a finding.
        understand.situation.circumstances = [c for c in understand.situation.circumstances if c.statement.strip()]
        understand.situation.actors = [a for a in understand.situation.actors if a.name.strip()]
        understand.situation.missing_information = [
            m for m in understand.situation.missing_information if m.strip().lower() not in ("unknown", "n/a", "none", "")]
        understand.decision.alternatives_considered = [
            m for m in understand.decision.alternatives_considered if m.strip().lower() not in ("unknown", "n/a", "none", "")]
        understand.assumptions = [a for a in understand.assumptions if a.strip()]

        query = " ".join([scenario.decision, scenario.context, understand.situation.summary] + [n.text for n in new_info])
        if memory_off:
            # the ablation: no case base, no lesson bank. Same model, same prompt shape, no precedent.
            matches = []
        else:
            matches = self._retrieve_canonical(understand)
        # A claim may only be called verified if it names a case that was actually retrieved.
        # Otherwise the model can self-certify, and confidence would reward its own assertion.
        retrieved_ids = {m.case_id for m in matches}

        def _audit_labels(items) -> None:
            for item in items:
                if item.label.value != "verified":
                    continue
                source = (item.source or "").lower()
                if not any(case_id in source for case_id in retrieved_ids):
                    item.label = EvidenceLabel.INFERENCE
                    item.source = (item.source or "no source given") + " [demoted from verified: no retrieved case cited]"

        _audit_labels(understand.situation.circumstances)

        async def _mem():
            if memory_off:
                return ([], ["memory disabled for this ablation: no bank was queried"]), None
            refs, notes = await self._recall_memory(query)
            return (refs, notes), None

        memory_refs, memory_notes = await run("memory", "Retrieving prior memory", _mem,
                                              fallback=([], ["Memory recall failed for this run."]))

        # Hindsight reflection writes its answer as a guidance document. That is an instruction drawn
        # from recorded outcomes, not evidence, so it is kept out of the evidence list and handed to
        # the model as its own labelled block instead of arriving as another recalled passage.
        if not memory_off:
            direct_lessons = await self._verified_lessons(query)
            seen_text = {(r.text or "")[:120] for r in memory_refs}
            memory_refs = [r for r in direct_lessons if (r.text or "")[:120] not in seen_text] + memory_refs

        guidance_refs = [r for r in memory_refs if GUIDANCE_PREFIX in (r.text or "")]
        if guidance_refs:
            memory_refs = [r for r in memory_refs if r not in guidance_refs]
        # The guidance document is short and does not always surface in a recall, so read the
        # reflections recorded by this store as well; either source is the same reflection text.
        # Only reflections that bear on this decision: this scenario's own, or one learned from the same
        # domain. The newest rows globally are not an instruction for an unrelated decision.
        # An ablation is meant to have no memory at all, and a reflection is memory: reading it here
        # would leave the memory-off run holding the one thing it is supposed to be without.
        stored = [] if memory_off else self.store.latest_guidance(
            2, scenario_id=scenario.scenario_id, domain=(matches[0].domain if matches else ""))
        # One reflection on the card, the newest that bears on this decision. Reflections accumulate in
        # the bank as outcomes are recorded, and concatenating an older one with the newest shows a reader
        # two versions of the same instruction, the stale one first.
        if stored:
            pieces = [stored[0]["text"].strip()]
        else:
            pieces = [((r.text or "").split(GUIDANCE_PREFIX, 1)[-1]).strip() for r in guidance_refs]
        seen: list[str] = []
        for piece in pieces:
            if piece and piece not in seen:
                seen.append(piece)
        guidance_text = "\n".join(seen)[:2000]

        cases_text = "\n\n".join(_case_brief(case_by_id(m.case_id)) for m in matches if case_by_id(m.case_id))
        transfer = await run("transfer", "Analysing comparable cases and adapting the idea",
            lambda: self.llm.json(stage="transfer", system=SYSTEM, schema=TransferOut, max_tokens=1500, user=(
                f"PROPOSED DECISION: {scenario.decision}\nCIRCUMSTANCES: {understand.situation.summary[:500]}\n{extra}\n\n"
                f"RECALLED MEMORY (verified outcomes and earlier predictions for related decisions; treat a verified "
                f"outcome as evidence and name its source when you rely on it):\n{_memory_brief(memory_refs)}\n\n"
                f"{_guidance_block(guidance_text)}"
                f"COMPARABLE CASES:\n{cases_text}\n\n"
                "Return case_analyses (one per case, case_id exactly as given: why_succeeded, why_failed, "
                "essential_conditions, incidental_conditions, transferable_lessons, non_transferable; at most 2 bullets each), "
                "then differences (at most 3: dimension, case_condition, current_condition, favours/undermines/neutral, note, "
                "affected groups) and adaptations (at most 3 that fit the current environment). One short bullet per field. Terse.")),
            fallback=TransferOut())

        actors_text = "; ".join(f"{a.name} ({a.level.value})" for a in understand.situation.actors)
        main_bearer = (getattr(understand.situation, "main_effect_bearer", "") or "").strip()
        # Never feed a placeholder in as an actor name: the model echoes it verbatim and the panel renders
        # "not extracted" as if it were a real affected group.
        if not actors_text:
            actors_text = ("none were extracted; name 3 to 5 affected groups yourself, using the decision's own "
                           "words for the people or bodies it touches")
        impact = await run("impact", "Predicting impacts and alternative futures",
            lambda: self.llm.json(stage="impact", system=SYSTEM, schema=ImpactOut, max_tokens=2000, user=(
                f"DECISION: {scenario.decision}\nSITUATION: {understand.situation.summary[:400]}\n"
                f"ACTORS AFFECTED (use these exact names as group where they fit): {actors_text}\n"
                f"MAIN EFFECT FALLS ON: {main_bearer or 'not named'}\n"
                "If the decision clearly affects a party that is missing from that list, add an entry for it and say why it "
                f"belongs in its net_reason.\n{extra}\n\n"
                f"TRANSFER: {transfer.model_dump_json()[:700]}\n\n"
                "Return: behavioural_response (2 sentences). impacts: one entry per actor above (3 to 5 entries), each with "
                "group = that actor's own name and level = that actor's level, plus one short bullet each for benefits, "
                "disadvantages, direct, indirect, short_term, long_term, behavioural_responses, adaptation_possibilities. "
                "Every entry must also carry net_direction, one of net_positive, net_negative or mixed, and net_reason, one "
                "sentence saying why it leans that way. Do not leave net_direction mixed unless the effects genuinely pull "
                "in both directions, and then say in net_reason which way it would tip and on what. Every actor above must "
                "appear: the group the decision actually lands on is often the one that is easiest to forget. "
                "branches: exactly 3 with names proposed, optimistic, adverse, each with description, 2 conditions, likelihood, "
                "1 key_risk. confidence 0-1, confidence_note, 2 uncertainty_notes, 2 what_would_change. JSON only, no reasoning.")),
            fallback=ImpactOut(
                behavioural_response=("Impact prediction was degraded in this run. The decision under analysis is unchanged: "
                                      + scenario.decision[:240]),
                confidence=0.35,
                confidence_note="The impact stage failed or timed out, so no forecast was produced. The run is marked degraded.",
                uncertainty_notes=["Impact prediction unavailable: the reasoning call failed or timed out."]))

        def _valid(items, model):
            out = []
            for item in items or []:
                try:
                    out.append(model.model_validate(item.model_dump() if hasattr(item, "model_dump") else item))
                except Exception:
                    continue
            return out

        _audit_labels(impact.impacts)
        impacts = _valid(impact.impacts, ImpactItem)
        _placeholders = {"", "not extracted", "unknown", "n/a", "none", "null", "undefined"}
        impacts = [i for i in impacts if (i.group or "").strip().lower() not in _placeholders]
        if not impacts and understand.situation.actors:
            impacts = [ImpactItem(group=a.name, level=a.level,
                                  benefits=[], disadvantages=[]) for a in understand.situation.actors[:7]]
        # The understand stage names the actors; the impact stage is asked for one entry each and can
        # quietly return fewer, which is how the group the recorded outcome is about (customers in a
        # mis-selling case, investors in a collapse) disappeared from the panel before the forecast was
        # written. Fill any gap here, flagged as an inference with no forecast, so the omission is visible
        # rather than invisible.
        if understand.situation.actors:
            have = {(i.group or "").strip().lower() for i in impacts}
            for actor in understand.situation.actors[:7]:
                if (actor.name or "").strip().lower() in have:
                    continue
                impacts.append(ImpactItem(
                    group=actor.name, level=actor.level, benefits=[], disadvantages=[],
                    net_direction="mixed",
                    net_reason="no forecast was produced for this group in this run: it was named as affected but the impact stage did not cover it"))
                logger.warning("impact stage returned no entry for actor %r; added a flagged placeholder", actor.name)
        branches = _valid(impact.branches, ScenarioBranch)
        if transfer.adaptations:
            branches.append(ScenarioBranch(
                name="adapted", description="The decision as modified by the adaptations above.",
                conditions=[a.change for a in transfer.adaptations[:2]],
                likelihood=impact.branches[0].likelihood if impact.branches else "moderate",
                key_risks=[a.risk for a in transfer.adaptations[:1]]))
        prediction = Prediction(
            behavioural_response=impact.behavioural_response,
            affected_groups=[i.group for i in impacts],
            impacts=impacts,
            branches=branches,
            confidence=impact.confidence,
            confidence_note=impact.confidence_note,
            uncertainty_notes=impact.uncertainty_notes,
            what_would_change=impact.what_would_change,
        )

        # Confidence is computed here from countable things, never asked of the model. The model's
        # own sentence is kept as prose underneath the auditable breakdown.
        counts = self._evidence_summary(understand, prediction)
        components, confidence, breakdown, baseline = self._score_confidence(
            understand, prediction, matches, transfer, new_info, memory_refs)
        model_note = impact.confidence_note.strip()
        prediction.confidence = confidence
        prediction.confidence_components = components
        prediction.confidence_baseline = baseline
        prediction.confidence_note = f"{breakdown} Model's own reading: {model_note}" if model_note else breakdown

        analysis = Analysis(
            analysis_id=f"an-{uuid.uuid4().hex[:10]}", scenario_id=scenario.scenario_id, version=version,
            created_at=datetime.now(timezone.utc), situation=understand.situation, decision=understand.decision,
            mechanisms=understand.mechanisms, cases=matches, case_analyses=transfer.case_analyses,
            context_differences=transfer.differences, adaptations=transfer.adaptations,
            prediction=prediction, memory_refs=memory_refs, memory_notes=memory_notes,
            guidance=guidance_text,
            assumptions=understand.assumptions, evidence_summary=counts,
            provider=self.llm.provider, model=self.llm.model, is_stub=False,
            latency_ms=int((time.perf_counter() - started) * 1000), stages=stages,
            ablation="memory-off" if memory_off else "",
        )

        if prior:
            fallback_revision = Revision(
                from_version=prior.version, to_version=version, new_information=new_info,
                recommendation_status="needs_adaptation",
                recommendation_note="The revision explanation could not be generated in this run; compare the two versions directly.",
                narrative="Revision narrative unavailable: the explanation stage was degraded.")

            async def _rev():
                return await self._revision(scenario, prior, analysis, new_info, memory_refs), None

            try:
                analysis.revision = await run("revision", "Explaining what changed and why", _rev)
            except Exception as exc:
                fallback_revision.recommendation_note += f" Reason: {str(exc)[:180]}"
                analysis.revision = fallback_revision

        analysis.stages = list(stages)  # pydantic copies on validation; keep the full trace

        await self._remember_analysis(analysis, scenario)
        self.store.save_analysis(analysis)
        self.store.touch_scenario(scenario.scenario_id)
        return analysis

    # ---------- memory ----------
    async def _recall_memory(self, query: str) -> tuple[list[MemoryRef], list[str]]:
        notes: list[str] = []
        refs: list[MemoryRef] = []
        per_bank_cap = {self.bank_lessons: 3, self.bank_cases: 4, self.bank_scenarios: 2}
        missions = {self.bank_cases: "Case base of documented decisions with their measured outcomes.",
                    self.bank_lessons: "Verified lessons from outcomes of analysed decisions.",
                    self.bank_scenarios: "Earlier predictions and their revisions."}
        for bank in (self.bank_lessons, self.bank_cases, self.bank_scenarios):
            try:
                ensure = getattr(self.memory, "aensure_bank", None) or getattr(self.memory, "ensure_bank", None)
                if ensure:
                    pending = ensure(bank_id=bank, mission=missions.get(bank, ""))
                    if asyncio.iscoroutine(pending):
                        await pending
            except Exception as exc:
                notes.append(f"{bank}: could not create bank ({str(exc)[:120]})")
            try:
                recall = getattr(self.memory, "arecall", None)
                got = await (recall(bank_id=bank, query=query, max_tokens=2000) if recall
                             else asyncio.to_thread(self.memory.recall, bank_id=bank, query=query, max_tokens=2000))
                refs.extend(sorted(got, key=lambda r: r.score, reverse=True)[: per_bank_cap.get(bank, 3)])
            except Exception as exc:
                notes.append(f"{bank}: {str(exc)[:160]}")
        if self.memory_state.get("backend") != "hindsight":
            notes.append(self.memory_state.get("note", ""))
        refs.sort(key=lambda r: r.score, reverse=True)
        seen, unique = set(), []
        for ref in refs:
            if ref.memory_id in seen:
                continue
            seen.add(ref.memory_id)
            unique.append(ref)
        return unique[:8], [n for n in notes if n]

    async def _ensure_cases_ingested(self, matches: list[CaseMatch]) -> list[str]:
        """Retain any case the memory does not hold yet. Returns the ids that failed, so the run can say so."""
        failed: list[str] = []
        if self.memory_state.get("backend") != "hindsight":
            return failed
        await self._reconcile_ingest_log()
        mission = "Case base of documented decisions with their measured outcomes, for transfer reasoning."
        for match in matches:
            doc_id = f"case:{match.case_id}"
            if self.store.already_ingested(doc_id):
                continue
            case = case_by_id(match.case_id)
            if not case:
                continue
            content = case_document(case)
            try:
                retain = getattr(self.memory, "aretain", None)
                ret = (retain(bank_id=self.bank_cases, content=content,
                              context="curated historical case base", document_id=doc_id,
                              metadata={"case_id": case.case_id, "source": (case.sources[0].title if case.sources else ""),
                                        "evidence_quality": case.evidence_quality},
                              tags=["case", case.domain]) if retain else
                       asyncio.to_thread(self.memory.retain, bank_id=self.bank_cases, content=content,
                                        context="curated historical case base", document_id=doc_id,
                                        metadata={"case_id": case.case_id, "source": (case.sources[0].title if case.sources else ""),
                                                  "evidence_quality": case.evidence_quality},
                                        tags=["case", case.domain]))
                await ret
                self.store.mark_ingested(doc_id, self.bank_cases)
            except Exception as exc:
                # one case failing to retain must not abandon the rest of this run's matches: the loop
                # carries on, the failure is returned, and the next analysis retries that case
                logger.warning("retaining %s failed: %s", doc_id, str(exc)[:200])
                failed.append(match.case_id)
                continue
        return failed

    async def _reconcile_ingest_log(self) -> None:
        """Ask Hindsight what it actually holds before believing the local log.

        A store can be recreated or restored while this SQLite log still says every document is
        in. When the case bank is empty but the log claims otherwise, the log is dropped so the
        documents are retained again instead of recall silently returning nothing.
        """
        if getattr(self, "_ingest_reconciled", False):
            return
        self._ingest_reconciled = True
        check = getattr(self.memory, "abank_is_empty", None)
        if check is None:
            return
        try:
            empty = await check(self.bank_cases)
        except Exception:
            return
        if empty is True and self.store.ingested_count():
            dropped = self.store.forget_ingested(self.bank_cases)
            if dropped:
                print(f"[memory] case bank was empty while the ingest log held {dropped} rows; re-ingesting",
                      flush=True)

    async def _remember_analysis(self, analysis: Analysis, scenario) -> None:
        failed_cases = await self._ensure_cases_ingested(analysis.cases)
        if failed_cases:
            self._record_memory_write_failure(
                analysis, "cases not retained: " + ", ".join(failed_cases[:3]))
        if self.memory_state.get("backend") != "hindsight":
            return
        if analysis.ablation:
            # An ablation run is a measurement, not a prediction about the decision. Writing it to the
            # scenario bank would put a prediction made *without* memory where memory-on retrieval reads,
            # which is exactly the contamination the comparison is supposed to rule out.
            logger.info("not storing the %s run %s in the scenario bank", analysis.ablation, analysis.analysis_id)
            return
        content = (
            f"Scenario '{scenario.title}' (analysis v{analysis.version}). Proposed decision: {scenario.decision}\n"
            f"Predicted behavioural response: {analysis.prediction.behavioural_response}\n"
            f"Confidence: {analysis.prediction.confidence:.2f}. Key uncertainty: {'; '.join(analysis.prediction.uncertainty_notes[:2])}\n"
            f"Adaptations proposed: {'; '.join(a.change for a in analysis.adaptations[:3])}"
        )
        try:
            retain = getattr(self.memory, "aretain", None)
            kwargs = dict(bank_id=self.bank_scenarios, content=content,
                          context=f"prediction for scenario {scenario.scenario_id}",
                          document_id=f"analysis:{analysis.analysis_id}",
                          metadata={"scenario_id": scenario.scenario_id, "analysis_id": analysis.analysis_id,
                                    "version": str(analysis.version), "source": "system prediction"},
                          tags=[f"scenario:{scenario.scenario_id}", "prediction"])
            if retain:
                await retain(**kwargs)
            else:
                await asyncio.to_thread(self.memory.retain, **kwargs)
            self.store.mark_ingested(f"analysis:{analysis.analysis_id}", self.bank_scenarios)
        except Exception as exc:
            logger.warning("storing analysis %s in memory failed: %s", analysis.analysis_id, str(exc)[:200])
            self._record_memory_write_failure(analysis, f"prediction not stored: {str(exc)[:160]}")

    @staticmethod
    def _record_memory_write_failure(analysis: Analysis, detail: str) -> None:
        """A memory write that failed has to be visible on the run, not swallowed.

        It goes into the stage trace, which the UI shows and the run log keeps, and into the memory notes
        the evidence panel renders as a warning, so an analysis cannot look clean when its memory write
        did not land.
        """
        analysis.stages = list(analysis.stages) + [StageTrace(
            stage="memory-write", label="Storing this run in memory", status="error",
            latency_ms=0, detail=detail)]
        if detail not in analysis.memory_notes:
            analysis.memory_notes.append(detail)

    async def remember_lesson(self, scenario_id: str, lesson: str, source: str, *,
                              analysis_id: str = "", outcome_id: str = "", subject: str = "") -> dict:
        """Retain a verified outcome as its own document in the lessons bank, and return its memory id."""
        if self.memory_state.get("backend") != "hindsight":
            raise MemoryUnavailable("the memory backend is not Hindsight, so nothing can be learned from this outcome")
        try:
            ensure = getattr(self.memory, "aensure_bank", None)
            if ensure:
                pending = ensure(bank_id=self.bank_lessons,
                                 mission="Verified lessons from outcomes of analysed decisions.")
                if asyncio.iscoroutine(pending):
                    await pending
            content = (
                f"Verified outcome for the decision: {subject or scenario_id}\n"
                f"What actually happened: {lesson}\n"
                f"Source: {source}\n"
                f"Recorded against analysis {analysis_id or 'unknown'} of scenario {scenario_id}."
            )
            document_id = f"outcome:{outcome_id or analysis_id or scenario_id}"
            kwargs = dict(bank_id=self.bank_lessons, content=content,
                          context=f"verified outcome recorded for scenario {scenario_id}",
                          document_id=document_id,
                          metadata={"scenario_id": scenario_id, "analysis_id": analysis_id,
                                    "outcome_id": outcome_id, "source": source, "verified": "true"},
                          tags=["lesson", "verified-outcome", f"scenario:{scenario_id}"])
            retain = getattr(self.memory, "aretain", None)
            if retain:
                await retain(**kwargs)
            else:
                await asyncio.to_thread(self.memory.retain, **kwargs)
            self.store.mark_ingested(document_id, self.bank_lessons)
            resolve = getattr(self.memory, "amemory_ids_for_document", None)
            memory_ids = await resolve(self.bank_lessons, document_id) if resolve else []

            # Hindsight's own reflection over the lessons bank: it reads the lessons already there
            # and answers with guidance for the next decision, which is a different thing from
            # recalling passages. Stored as its own document, tagged reflection, so the next run
            # surfaces it as guidance and a reader can tell the two apart.
            guidance = ""
            guidance_id = ""
            reflect = getattr(self.memory, "areflect", None)
            if reflect:
                try:
                    # Bounded on purpose: reflection is an agentic loop on a free-tier model and it
                    # can take minutes. Recording an outcome must not wait for it.
                    reflection = await asyncio.wait_for(
                        reflect(
                            bank_id=self.bank_lessons,
                            query=(f"A decision is being made about: {subject or scenario_id}. "
                                   f"A verified outcome was just recorded: {lesson[:400]}. "
                                   f"Source of that outcome: {source or 'not recorded'}. "
                                   f"Open with one sentence that names where the lesson comes from: the decision "
                                   f"it was learned from, the jurisdiction or country it happened in named "
                                   f"separately from the authority, and the report or authority, using the source "
                                   f"given above. After that sentence, say what the next decision "
                                   f"about this kind of choice should take from the lessons in this bank."),
                        ),
                        timeout=REFLECT_TIMEOUT_S,
                    )
                    reflection = reflection or {}
                    guidance = str(reflection.get("text") or reflection.get("answer") or "").strip()[:2000]
                except asyncio.TimeoutError:
                    guidance = ""
                    logger.warning("Hindsight reflect did not finish within %ss; the lesson is recorded "
                                   "and the guidance can be produced later", REFLECT_TIMEOUT_S)
                except Exception as exc:  # reflection is additive; a failure must not lose the lesson
                    guidance = ""
                    logger.warning("Hindsight reflect failed after recording an outcome: %s", str(exc)[:200])
            if guidance:
                guidance_id = f"reflection:{outcome_id or analysis_id or scenario_id}"
                reflect_kwargs = dict(
                    bank_id=self.bank_lessons,
                    content=f"Guidance drawn from recorded outcomes: {guidance}",
                    context=f"reflection after the outcome recorded for scenario {scenario_id}",
                    document_id=guidance_id,
                    metadata={"scenario_id": scenario_id, "outcome_id": outcome_id,
                              "source": "Hindsight reflect", "kind": "guidance"},
                    tags=["reflection", "guidance", f"scenario:{scenario_id}"])
                try:
                    if retain:
                        await retain(**reflect_kwargs)
                    else:
                        await asyncio.to_thread(self.memory.retain, **reflect_kwargs)
                except Exception as exc:
                    logger.warning("storing the reflection failed: %s", str(exc)[:200])
                    guidance_id = ""
            return {"document_id": document_id, "memory_ids": memory_ids,
                    "guidance": guidance, "guidance_id": guidance_id}
        except MemoryUnavailable:
            raise
        except Exception as exc:
            raise MemoryUnavailable(f"retaining the lesson failed: {str(exc)[:300]}") from exc

    async def _revision(self, scenario, prior: Analysis, current: Analysis, new_info: list[NewInformation],
                        memory_refs: list[MemoryRef]):
        prior_brief = {
            "version": prior.version,
            "behavioural_response": prior.prediction.behavioural_response,
            "confidence": prior.prediction.confidence,
            "cases": [c.case_id for c in prior.cases],
            "groups": [i.group for i in prior.prediction.impacts],
            "adaptations": [a.change for a in prior.adaptations][:4],
            "uncertainties": prior.prediction.uncertainty_notes[:4],
        }
        current_brief = {
            "version": current.version,
            "behavioural_response": current.prediction.behavioural_response,
            "confidence": current.prediction.confidence,
            "cases": [c.case_id for c in current.cases],
            "groups": [i.group for i in current.prediction.impacts],
            "adaptations": [a.change for a in current.adaptations][:4],
        }
        allowed = {r.memory_id for r in memory_refs}
        out, _ = await self.llm.json(stage="revision", system=SYSTEM, schema=RevisionOut, max_tokens=1200, user=(
            f"NEW INFORMATION ADDED ({[n.label.value for n in new_info]}): " + "; ".join(n.text for n in new_info) + "\n\n"
            f"PRIOR ANALYSIS (v{prior.version}): {prior_brief}\n\nREVISED ANALYSIS (v{current.version}): {current_brief}\n\n"
            f"RETRIEVED MEMORIES (cite only these ids):\n{_memory_brief(memory_refs)}\n\n"
            "Explain exactly what changed between the two analyses and why: changed assumptions, which cases lost relevance "
            "and which gained, likelihood shifts, groups affected differently, whether the recommendation still holds, "
            "and what did not change. For memory_attributions you MUST name at least one memory from the list above that "
            "moved your reasoning, with the analysis elements it changed."))
        # deterministic guards: a case that was never retrieved cannot be de-ranked or promoted, and a
        # bare evidence label is not an assumption.
        allowed_cases = {c.case_id for c in prior.cases} | {c.case_id for c in current.cases}
        out.dereanked_cases = [c for c in out.dereanked_cases if any(cid in c for cid in allowed_cases)]
        out.promoted_cases = [c for c in out.promoted_cases if any(cid in c for cid in allowed_cases)]
        out.changed_assumptions = [a for a in out.changed_assumptions
                                   if a.strip().lower() not in ("hypothetical", "inference", "verified", "user_claim", "hypothesis")]
        # deterministic guard: a citation that was never retrieved cannot appear
        out.memory_attributions = [a for a in out.memory_attributions if a.memory_id in allowed]
        if not out.memory_attributions and memory_refs:
            # the model declined to name one; attribute by evidence overlap, and say so
            changed_text = " ".join(out.changed_assumptions + out.dereanked_cases + out.promoted_cases + [out.narrative])
            changed_tokens = set(tokens(changed_text))
            scored = []
            for ref in memory_refs:
                overlap = len(changed_tokens & set(tokens(ref.text)))
                if overlap:
                    scored.append((overlap, ref))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            for overlap, ref in scored[:2]:
                out.memory_attributions.append(MemoryAttribution(
                    memory_id=ref.memory_id, text=ref.text[:300], source=ref.source,
                    changed=["revision reasoning"],
                    note=f"Attributed by evidence overlap ({overlap} shared terms), not chosen by the model."))
        for attribution in out.memory_attributions:
            if not attribution.changed:
                attribution.changed = ["revision reasoning"]
                attribution.note = (attribution.note + " " if attribution.note else "") + \
                    "The model named this memory but did not itemise what it changed."
            match = next((r for r in memory_refs if r.memory_id == attribution.memory_id), None)
            if match and not attribution.source:
                attribution.source = match.source or match.metadata.get("source", "")
        return Revision(from_version=prior.version, to_version=current.version, new_information=new_info,
                        changed_assumptions=out.changed_assumptions, dereanked_cases=out.dereanked_cases,
                        promoted_cases=out.promoted_cases, likelihood_shifts=out.likelihood_shifts,
                        groups_affected_differently=out.groups_affected_differently,
                        recommendation_status=out.recommendation_status, recommendation_note=out.recommendation_note,
                        memory_attributions=out.memory_attributions, what_did_not_change=out.what_did_not_change,
                        narrative=out.narrative)


    # ---------- retrieval on structure, not on wording ----------
    @staticmethod
    def _canonical_forms(understand: UnderstandOut) -> list[str]:
        """The decision as structure: mechanisms, actor types, objective, constraints.

        Two phrasings of one decision should land on the same structure, so the retrieval query stops
        depending on the words the analyst happened to type. Several forms are produced and fused.
        """
        mechanisms = ", ".join(m.name for m in understand.mechanisms) or "no mechanism extracted"
        levels = sorted({a.level.value for a in (understand.situation.actors or [])}) or ["unspecified"]
        groups = "; ".join(a.name for a in (understand.situation.actors or [])[:5])
        constraints = "; ".join(understand.decision.constraints or []).strip() or "none stated"
        objective = understand.decision.objective or understand.decision.title
        return [
            f"{mechanisms}. {objective}",
            f"{mechanisms}. affects {groups or 'unspecified groups'}",
            f"{mechanisms}. constraints: {constraints}. actors: {', '.join(levels)}",
        ]

    def _retrieve_canonical(self, understand: UnderstandOut, limit: int = 3) -> list[CaseMatch]:
        """Retrieve on each canonical form and fuse by reciprocal rank, so no single phrasing wins."""
        fused: dict[str, float] = {}
        best: dict[str, CaseMatch] = {}
        for form in self._canonical_forms(understand):
            for rank, match in enumerate(retrieve(self.cases, decision_text=form, situation=understand.situation,
                                                  mechanisms=understand.mechanisms, limit=limit + 2), start=1):
                fused[match.case_id] = fused.get(match.case_id, 0.0) + 1.0 / (60 + rank)
                current = best.get(match.case_id)
                if current is None or match.score > current.score:
                    best[match.case_id] = match
        ordered = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        out = []
        for case_id, fused_score in ordered:
            match = best[case_id]
            breakdown = dict(match.score_breakdown or {})
            breakdown["fused_rrf"] = round(fused_score, 4)
            out.append(match.model_copy(update={"score_breakdown": breakdown}))
        return out

    # ---------- helpers ----------
    @staticmethod
    def _score_confidence(understand: UnderstandOut, prediction: Prediction, matches: list[CaseMatch],
                          transfer: TransferOut, new_info: list[NewInformation],
                          memory_refs: list[MemoryRef] | None = None
                          ) -> tuple[dict[str, float], float, str, float]:
        """Auditable confidence: every input is a count, and adding a constraining fact can lower it."""
        labelled = list(understand.situation.circumstances) + list(prediction.impacts)
        total = max(1, len(labelled))
        verified = sum(1 for x in labelled if x.label.value == "verified")
        unverified = sum(1 for x in labelled if x.label.value in ("user_claim", "hypothetical"))
        inference = sum(1 for x in labelled if x.label.value in ("inference", "hypothesis"))
        filled = {c.dimension.value for c in understand.situation.circumstances if c.statement.strip()}
        strength = {"high": 1.0, "medium": 0.6, "low": 0.25}
        # Support counts cases that share a causal mechanism with this decision. That gate needs the
        # mechanisms the understand stage extracted; when it extracted none (a degraded run) the gate
        # cannot fire, and reporting 0.00 would say "no supporting case" when the truth is "no mechanism
        # was available to match on". Score the cases retrieval did return, and label it in the breakdown.
        mechanisms_available = bool(getattr(understand, "mechanisms", None))
        if mechanisms_available:
            supporting = [m for m in matches if m.shared_mechanisms]
        else:
            supporting = list(matches)
        case_support = min(1.0, sum(strength.get(m.transferability.value, 0.5) for m in supporting) / 2.0)
        favours = sum(1 for d in transfer.differences if d.direction == "favours")
        undermines = sum(1 for d in transfer.differences if d.direction == "undermines")
        direction = 0.5 if (favours + undermines) == 0 else favours / (favours + undermines)
        unresolved = min(1.0, (len(understand.assumptions) + len(understand.situation.missing_information)) / 4.0)
        unverified_share = unverified / total
        new_unverified = min(1.0, len([n for n in new_info if n.label.value != "verified"]) / 2.0)
        lesson_score, lessons_direct, lessons_recalled = Pipeline._lesson_support(
            memory_refs or [], understand, prediction)
        components = {
            "verified_claims": round(verified / total, 3),
            "verified_lessons": round(lesson_score, 3),
            "unverified_claims": round(unverified_share, 3),
            "inference_claims": round(inference / total, 3),
            "case_support": round(case_support, 3),
            "dimension_coverage": round(len(filled) / 6.0, 3),
            "case_vs_current_direction": round(direction, 3),
            "unresolved_items": round(unresolved, 3),
            "new_unverified_information": round(new_unverified, 3),
        }

        # Every weight has a sentence behind it, in WEIGHTS below and in the README. A component that
        # cannot carry signal for this run is dropped from the denominator rather than scored zero:
        # a fresh decision has nothing verified yet, and charging it for that made every new scenario
        # start in the forties regardless of the evidence.
        applicable = {
            "verified_claims": verified > 0 or bool(matches),
            "verified_lessons": True,
            "unverified_claims": True,
            "inference_claims": True,
            "case_support": True,
            "dimension_coverage": bool(understand.situation.circumstances),
            "case_vs_current_direction": (favours + undermines) > 0,
            "unresolved_items": True,
            "new_unverified_information": bool(new_info),
        }

        def _score(comps: dict[str, float], applies: dict[str, bool]) -> float:
            num = sum(WEIGHTS[k] * comps[k] for k in WEIGHTS if applies.get(k, True))
            den = sum(WEIGHTS[k] for k in WEIGHTS if applies.get(k, True)) or 1.0
            return round(min(0.90, max(0.15, num / den)), 2)

        score = _score(components, applicable)

        # the baseline: the same decision scored with no comparable case and no lesson recalled
        baseline_components = dict(components, case_support=0.0, verified_lessons=0.0,
                                   case_vs_current_direction=0.5)
        baseline_applicable = dict(applicable, verified_claims=verified > 0,
                                   case_vs_current_direction=(favours + undermines) > 0)
        baseline = _score(baseline_components, baseline_applicable)

        confidence = score
        breakdown = (
            f"Computed from: {verified} of {total} claims verified against a cited source, "
            f"{inference} inference, {unverified} unverified (user claim or hypothetical); "
            f"case support {components['case_support']:.2f}"
            f"{'' if mechanisms_available else ' (no mechanisms extracted, scored from the cases retrieval returned)'}, "
            f"dimension coverage {components['dimension_coverage']:.2f}, "
            f"case-vs-current balance {components['case_vs_current_direction']:.2f}, "
            f"unresolved items {components['unresolved_items']:.2f}, "
            f"new unverified information {components['new_unverified_information']:.2f}, "
            f"verified lessons recalled {lessons_direct} direct of {lessons_recalled}. "
            f"Scored {score:.2f} against a {baseline:.2f} baseline for the same decision with no comparable case.")
        return components, confidence, breakdown, baseline

    @staticmethod
    def _lesson_support(memory_refs: list[MemoryRef], understand: UnderstandOut, prediction: Prediction):
        """A verified outcome counts only if it is verified and bears on this decision; a lesson that is
        merely recalled counts a little, an unverified outcome counts for nothing."""
        query = set(tokens(" ".join([understand.decision.title, understand.decision.description,
                                     understand.situation.summary] + [i.group for i in prediction.impacts])))
        direct = 0
        recalled = 0
        for ref in memory_refs:
            meta = ref.metadata or {}
            verified = str(meta.get("verified", "")).lower() == "true"
            is_outcome = str(meta.get("document_id", "")).startswith("outcome:") or "verified-outcome" in str(ref.kind)
            if not (verified or is_outcome):
                continue
            recalled += 1
            if len(query & set(tokens(ref.text))) >= 3:
                direct += 1
        score = min(1.0, 0.75 * direct + 0.15 * max(0, recalled - direct))
        return score, direct, recalled

    @staticmethod
    def _evidence_summary(understand: UnderstandOut, prediction: Prediction) -> dict[str, int]:
        counts = {"verified": 0, "user_claim": 0, "hypothetical": 0, "hypothesis": 0, "inference": 0}
        for circumstance in understand.situation.circumstances:
            counts[circumstance.label.value] = counts.get(circumstance.label.value, 0) + 1
        for impact in prediction.impacts:
            counts[impact.label.value] = counts.get(impact.label.value, 0) + 1
        return counts
