"""Regression tests for defects found during the independent audit.

Run from backend/:  python -m unittest discover -s tests -v
No network, no LLM, no Hindsight server: everything here is deterministic Python.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.dataset.loader import load_cases
from app.pipeline import ImpactOut, TransferOut
from app.retrieval import _query_domains, lexical_tokens, retrieve
from app.schemas import ContextDifference, ImpactItem, ScenarioBranch, Situation, Circumstance, Dimension, Mechanism

BENCH_FILE = Path(__file__).with_name("retrieval_bench.json")


def _mechs(names):
    return [Mechanism(name=n, description="", domain="policy", why_it_matters="") for n in names]


def _situation(summary, dimensions):
    return Situation(summary=summary,
                     circumstances=[Circumstance(dimension=Dimension(d), statement="s") for d in dimensions])


class LiteralFieldCoercion(unittest.TestCase):
    """Bug 1: a missing or paraphrased `direction` used to fail the whole transfer stage."""

    def test_missing_direction_defaults_to_neutral(self):
        out = TransferOut.model_validate({"differences": [
            {"dimension": "economic", "case_condition": "a", "current_condition": "b", "note": "n"}]})
        self.assertEqual(out.differences[0].direction, "neutral")

    def test_paraphrased_direction_is_mapped(self):
        cases = {"weakens it": "undermines", "supports the case": "favours", "Neutral": "neutral", "erodes": "undermines"}
        for text, expected in cases.items():
            out = TransferOut.model_validate({"differences": [
                {"dimension": "economic", "case_condition": "a", "current_condition": "b",
                 "direction": text, "note": "n"}]})
            self.assertEqual(out.differences[0].direction, expected, text)

    def test_paraphrased_branch_name_is_mapped(self):
        branch = ScenarioBranch.model_validate({"name": "Adverse scenario", "description": "d"})
        self.assertEqual(branch.name, "adverse")


class AliasAndCoercion(unittest.TestCase):
    """Bug 2: adaptations and case lessons returned under other keys rendered as blank strings."""

    def test_adaptation_aliases(self):
        out = TransferOut.model_validate({"adaptations": [
            {"adaptation": "Stagger days off by sector", "reason": "coverage holds",
             "effect": "no service loss", "risk_note": "complex rota"}]})
        adaptation = out.adaptations[0]
        self.assertEqual(adaptation.change, "Stagger days off by sector")
        self.assertEqual(adaptation.rationale, "coverage holds")
        self.assertEqual(adaptation.expected_effect, "no service loss")
        self.assertEqual(adaptation.risk, "complex rota")

    def test_string_adaptation_lands_in_change(self):
        out = TransferOut.model_validate({"adaptations": ["Stagger days off by sector"]})
        self.assertEqual(out.adaptations[0].change, "Stagger days off by sector")

    def test_lesson_alias_reaches_transferable_lessons(self):
        out = TransferOut.model_validate({"case_analyses": [
            {"case_id": "x", "lesson": "coordination overhead is what to cut"}]})
        self.assertEqual(out.case_analyses[0].transferable_lessons, ["coordination overhead is what to cut"])

    def test_dict_keyed_circumstances_become_a_list(self):
        """The model answering circumstances as an object used to collapse into one empty item."""
        from app.pipeline import UnderstandOut
        out = UnderstandOut.model_validate({
            "situation": {"summary": "s", "circumstances": {
                "economic": "tight labour market", "cultural": "long-hours norm",
                "material_geographic": "compact city", "political_institutional": "strong unions"}},
            "decision": {"title": "t", "description": "d", "objective": "o", "decision_maker": "m"}})
        statements = [c.statement for c in out.situation.circumstances]
        self.assertEqual(len(statements), 4)
        self.assertTrue(all(statements))

    def test_impact_level_and_label_coerce(self):
        item = ImpactItem.model_validate({"group": "nurses", "level": "frontline staff"})
        self.assertEqual(item.level.value, "group")
        self.assertEqual(item.label.value, "inference")

    def test_impact_out_with_only_a_sentence(self):
        out = ImpactOut.model_validate({"behavioural_response": "Drivers shift to the metro."})
        self.assertEqual(out.behavioural_response, "Drivers shift to the metro.")


class RetrievalGuarantees(unittest.TestCase):
    """Bug 3 and the relevance floor: no precedent must mean no result, and the apt case must surface."""

    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        cls.bench = json.loads(BENCH_FILE.read_text())

    def test_nonsense_returns_nothing(self):
        for row in self.bench["nonsense"]:
            got = retrieve(self.cases, decision_text=row["query"],
                           situation=_situation(row["context"], row["dimensions"]),
                           mechanisms=_mechs(row["mechanisms"]), limit=3)
            self.assertEqual(got, [], row["query"])

    def test_benchmark_hit_at_three(self):
        hits = 0
        for row in self.bench["queries"]:
            got = [m.case_id for m in retrieve(self.cases, decision_text=row["query"],
                                               situation=_situation(row["context"], row["dimensions"]),
                                               mechanisms=_mechs(row["mechanisms"]), limit=3)]
            if any(case_id in row["expected"] for case_id in got):
                hits += 1
        ratio = hits / len(self.bench["queries"])
        self.assertGreaterEqual(ratio, 0.90, f"hit@3 fell to {ratio:.3f}")

    def test_the_query_domain_comes_from_the_wording_not_the_dimension(self):
        # every case in the bank shares the demo's dimensions, so a dimension says nothing about what
        # the decision is about; the domain has to be derived from the proposal's own wording
        domains = _query_domains(self.cases, lexical_tokens(
            "charge drivers to enter the city centre at peak times congestion cordon"))
        self.assertIn("urban transport pricing", domains)
        self.assertNotIn("sugar and sin taxes", domains)

    def test_wording_alone_cannot_admit_an_off_domain_case(self):
        # "charge", "levy" and "tax" are one synonym group, which is how a sugar tax reached a
        # road-charging question: wording overlap now needs a shared domain, not a shared dimension
        row = self.bench["queries"][0]
        got = [m.case_id for m in retrieve(self.cases, decision_text=row["query"],
                                           situation=_situation(row["context"], row["dimensions"]),
                                           mechanisms=[], limit=6)]
        self.assertTrue(got)
        self.assertNotIn("mex-sugar-tax-2014", got)

    def test_mechanism_slug_naming_does_not_change_the_ranking(self):
        row = self.bench["queries"][0]
        spaced = [name.replace("-", " ") for name in row["mechanisms"]]
        a = [m.case_id for m in retrieve(self.cases, decision_text=row["query"],
                                         situation=_situation(row["context"], row["dimensions"]),
                                         mechanisms=_mechs(row["mechanisms"]), limit=3)]
        b = [m.case_id for m in retrieve(self.cases, decision_text=row["query"],
                                         situation=_situation(row["context"], row["dimensions"]),
                                         mechanisms=_mechs(spaced), limit=3)]
        self.assertEqual(a, b)

    def test_score_breakdown_names_every_channel(self):
        row = self.bench["queries"][0]
        got = retrieve(self.cases, decision_text=row["query"],
                       situation=_situation(row["context"], row["dimensions"]),
                       mechanisms=_mechs(row["mechanisms"]), limit=1)
        self.assertTrue(got)
        for key in ("mechanism", "lexical", "embedding", "fused", "title"):
            self.assertIn(key, got[0].score_breakdown)


class RetryPolicy(unittest.TestCase):
    """Rate limits: two bounded retries, a distinct error, and a wait that cannot eat the stage budget."""

    class _Response:
        def __init__(self, status_code, payload=None, headers=None):
            self.status_code = status_code
            self._payload = payload or {}
            self.headers = headers or {}
            self.text = str(payload)[:200]

        def json(self):
            return self._payload

    class _Client:
        def __init__(self, responses):
            self._responses = list(responses)
            self.calls = 0

        async def post(self, url, **kwargs):
            self.calls += 1
            if self._responses:
                return self._responses.pop(0)
            return RetryPolicy._Response(200, {"choices": [{"message": {"content": "{\"ok\": true}"}}]})

    def _route(self, client, provider="gemini"):
        return {"provider": provider, "model": "test-model", "base_url": "", "client": client}

    def _llm_with(self, client):
        from app.llm import LLM
        llm = LLM.__new__(LLM)
        llm.provider = "gemini"
        llm._model = "test-model"
        llm._timeout = 30
        llm.routes = [self._route(client)]
        return llm

    def test_two_rate_limits_then_success_recovers_quickly(self):
        import asyncio, time
        from app.llm import LLM
        client = RetryPolicy._Client([RetryPolicy._Response(429, headers={"retry-after": "0.2"}),
                                      RetryPolicy._Response(429, headers={"retry-after": "0.2"})])
        llm = self._llm_with(client)
        from app.config import settings
        original_interval = settings.llm_min_interval_s
        settings.llm_min_interval_s = 0.0
        started = time.perf_counter()
        route = llm.routes[0]
        try:
            content, retries = asyncio.run(
                LLM._complete(llm, route, "m", "s", "u", 0.0, 10, time.perf_counter() + 60))
        finally:
            settings.llm_min_interval_s = original_interval
        elapsed = time.perf_counter() - started
        self.assertEqual(retries, 2)
        self.assertIn("ok", content)
        self.assertLess(elapsed, 6.0, f"waited {elapsed:.1f}s for two retries")

    def test_persistent_rate_limit_raises_a_distinct_error(self):
        import asyncio, time
        import app.llm as llm_module
        from app.llm import LLM, LLMRateLimited, MAX_RETRIES
        client = RetryPolicy._Client([RetryPolicy._Response(429) for _ in range(MAX_RETRIES + 1)])
        llm = self._llm_with(client)
        from app.config import settings
        original = llm_module.RATE_LIMIT_WAIT_S
        llm_module.RATE_LIMIT_WAIT_S = 0.01
        original_interval = settings.llm_min_interval_s
        settings.llm_min_interval_s = 0.0
        try:
            started = time.perf_counter()
            with self.assertRaises(LLMRateLimited) as caught:
                asyncio.run(LLM._complete(llm, llm.routes[0], "m", "s", "u", 0.0, 10, time.perf_counter() + 60))
        finally:
            llm_module.RATE_LIMIT_WAIT_S = original
            settings.llm_min_interval_s = original_interval
        self.assertIn(f"rate limited (429) after {MAX_RETRIES} retries", str(caught.exception))
        self.assertEqual(client.calls, MAX_RETRIES + 1)
        self.assertLess(time.perf_counter() - started, 6.0)


    def test_primary_rate_limit_falls_back_to_the_second_provider(self):
        """A stage the primary keeps refusing is served by the fallback, same schema, and says so."""
        import asyncio
        from app.llm import LLM
        from app.schemas import Loose

        class Tiny(Loose):
            ok: str = ""

        class OkClient(RetryPolicy._Client):
            async def post(self, url, **kwargs):
                self.calls += 1
                return RetryPolicy._Response(200, {"choices": [{"message": {"content": "{\"ok\": \"yes\"}"}}]})

        import app.llm as llm_module
        from app.llm import MAX_RETRIES
        primary = RetryPolicy._Client([RetryPolicy._Response(429) for _ in range(MAX_RETRIES + 1)])
        fallback = OkClient([])
        llm = LLM.__new__(LLM)
        llm.provider = "gemini"
        llm._model = "test-model"
        llm._timeout = 30
        llm.routes = [self._route(primary, "gemini"), self._route(fallback, "groq")]

        from app.config import settings
        original = llm_module.RATE_LIMIT_WAIT_S
        llm_module.RATE_LIMIT_WAIT_S = 0.01
        original_interval = settings.llm_min_interval_s
        settings.llm_min_interval_s = 0.0
        try:
            parsed, result = asyncio.run(llm.json(stage="understand", system="s", user="u", schema=Tiny))
        finally:
            llm_module.RATE_LIMIT_WAIT_S = original
        self.assertEqual(parsed.ok, "yes")
        self.assertEqual(result.provider, "groq")
        self.assertTrue(result.fell_back)
        self.assertEqual(primary.calls, MAX_RETRIES + 1)
        self.assertEqual(fallback.calls, 1)

    def test_retry_wait_is_bounded(self):
        from app.llm import BACKOFF_CAP_S, JITTER_S, RATE_LIMIT_CAP_S, LLM
        for attempt in (1, 2, 3):
            wait = LLM._retry_wait(attempt, None)
            self.assertLessEqual(wait, BACKOFF_CAP_S + JITTER_S)
        self.assertLessEqual(LLM._retry_wait(1, None, rate_limited=True), RATE_LIMIT_CAP_S + JITTER_S)
        class R:
            headers = {"retry-after": "20"}
        # a provider that asks for 20s gets 20s: the pacing commit raised the cap on purpose
        self.assertGreaterEqual(LLM._retry_wait(1, R()), 20.0)
        self.assertLessEqual(LLM._retry_wait(1, R()), RATE_LIMIT_CAP_S + JITTER_S)

    def test_stage_trace_carries_retries(self):
        from app.schemas import StageTrace
        trace = StageTrace(stage="impact", label="Predicting", retries=2)
        self.assertEqual(trace.retries, 2)


if __name__ == "__main__":
    unittest.main()


class GovernmentCaseBase(unittest.TestCase):
    """The curated base has to stay usable by the pipeline, not just well written."""

    def test_every_case_has_a_source_a_year_a_domain_and_the_fields_the_pipeline_reads(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 55)
        for c in cases:
            with self.subTest(case=c.case_id):
                self.assertTrue(c.sources, "no source")
                for s in c.sources:
                    self.assertTrue(s.title.strip() and s.publisher.strip())
                # datable either by a dated source or by a period that starts in a year
                self.assertTrue(any(s.year for s in c.sources) or str(c.period)[:4].isdigit(),
                                "no dated source and no dated period")
                self.assertTrue(c.domain.strip())
                self.assertTrue(c.decision.strip() and c.context.strip())
                self.assertTrue(c.groups and c.objectives and c.documented_outcomes)
                self.assertTrue(c.mechanisms, "no mechanism keys, retrieval cannot match on them")
                self.assertGreaterEqual(len(c.circumstances), 3, "fewer than three circumstance dimensions")
                self.assertTrue(all(v.strip() for v in c.circumstances.values()), "blank circumstance")
                years = [s.year for s in c.sources if s.year]
                self.assertTrue(all(1850 <= y <= 2026 for y in years), f"implausible source years {years}")

    def test_government_scenario_recalls_a_government_case(self):
        cases = load_cases()
        matches = retrieve(cases, decision_text="Charge drivers a daily fee to enter the city centre and spend the money on buses",
                           situation=_situation("Congested capital with a strong transit network.", []),
                           mechanisms=_mechs(["price-signal", "substitute-capacity"]), limit=3)
        self.assertTrue(matches, "retrieval returned nothing for a congestion-charging decision")
        # The point is that a government decision recalls a government congestion-pricing case, not that it
        # recalls one particular record: after the duplicate London and Stockholm records were merged the top
        # match is Singapore's ERP, which is the same kind of decision. Assert the kind, not the id.
        self.assertEqual(matches[0].domain, "urban transport pricing",
                         f"top match was {matches[0].case_id} in {matches[0].domain}")


class ProviderPacing(unittest.TestCase):
    """A burst of calls is what trips the provider's per-minute cap."""

    def test_pacing_enforces_a_minimum_interval(self):
        import asyncio
        import time
        import app.llm as llm_module
        from app.config import settings

        original = settings.llm_min_interval_s
        try:
            settings.llm_min_interval_s = 0.4
            llm_module._last_call_at = 0.0

            async def two_calls():
                await llm_module.LLM._pace()
                await llm_module.LLM._pace()

            started = time.perf_counter()
            asyncio.run(two_calls())
            self.assertGreaterEqual(time.perf_counter() - started, 0.35)
        finally:
            settings.llm_min_interval_s = original


class MemoryDegradation(unittest.TestCase):
    """A dead bank has to surface as a note, not as a silent empty memory panel."""

    def test_memory_notes_report_a_failed_bank(self):
        import asyncio
        from app.pipeline import Pipeline

        class DeadBackend:
            def aensure_bank(self, **kwargs):
                raise RuntimeError("All connection attempts failed")

            async def arecall(self, **kwargs):
                raise RuntimeError("All connection attempts failed")

        pipeline = Pipeline.__new__(Pipeline)
        pipeline.memory = DeadBackend()
        pipeline.memory_state = {"backend": "hindsight", "note": ""}
        pipeline.bank_cases = "decision-intel-cases"
        pipeline.bank_lessons = "decision-intel-lessons"
        pipeline.bank_scenarios = "decision-intel-scenarios"
        refs, notes = asyncio.run(pipeline._recall_memory("four-day week"))
        self.assertEqual(refs, [])
        self.assertTrue(notes)
        self.assertTrue(any("decision-intel-cases" in n for n in notes))


class GuidanceStaysWithItsDecision(unittest.TestCase):
    """A reflection learned from one decision must not become the instruction for an unrelated one."""

    def _store(self):
        import tempfile
        from pathlib import Path
        from app.store import Store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Store(Path(tmp.name) / "test.db")

    def test_guidance_for_another_scenario_and_domain_is_not_returned(self):
        store = self._store()
        store.record_guidance("reflection:out-a", "sc-road", "charge the cordon at peak times",
                             domain="urban transport pricing")
        self.assertEqual([row["id"] for row in store.latest_guidance(2, scenario_id="sc-road")],
                         ["reflection:out-a"])
        # the same domain in a different scenario still gets it: a second decision of the same kind
        self.assertEqual([row["id"] for row in store.latest_guidance(
            2, scenario_id="sc-road-2", domain="urban transport pricing")], ["reflection:out-a"])
        # an unrelated domain gets nothing, which is the leak this closes
        self.assertEqual(store.latest_guidance(2, scenario_id="sc-labour", domain="labour market policy"), [])

    def test_guidance_survives_a_database_created_before_the_domain_column(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from app.store import Store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "old.db"
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE guidance(id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, text TEXT NOT NULL,"
                     " created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO guidance VALUES('reflection:old','sc-old','old text','2026-12-16T00:00:00')")
        conn.commit()
        conn.close()
        store = Store(path)
        self.assertEqual([row["id"] for row in store.latest_guidance(2, scenario_id="sc-old")],
                         ["reflection:old"])


class CaseIngestContinues(unittest.TestCase):
    """One case failing to retain must not abandon the rest of this run's matches."""

    def test_a_failed_retain_does_not_abandon_the_remaining_cases(self):
        import asyncio
        from app.pipeline import Pipeline
        from app.schemas import CaseMatch

        retained = []

        class FlakyMemory:
            async def aretain(self, *, bank_id, content, context, document_id=None, metadata=None, tags=None):
                if document_id == "case:sg-erp-congestion-1975":
                    raise RuntimeError("retain exploded")
                retained.append(document_id)

        class Log:
            def already_ingested(self, doc_id):
                return False

            def mark_ingested(self, doc_id, bank):
                return None

        pipeline = Pipeline.__new__(Pipeline)
        pipeline.memory = FlakyMemory()
        pipeline.store = Log()
        pipeline.memory_state = {"backend": "hindsight", "note": ""}
        pipeline.bank_cases = "decision-intel-cases"
        pipeline._ingest_reconciled = True
        matches = [CaseMatch(case_id="sg-erp-congestion-1975", title="A", domain="d", score=0.9,
                             transferability="high"),
                   CaseMatch(case_id="uk-london-congestion-charge-2003", title="B", domain="d", score=0.8,
                             transferability="high")]
        asyncio.run(pipeline._ensure_cases_ingested(matches))
        self.assertIn("case:uk-london-congestion-charge-2003", retained)


class RetiredMemoryClients(unittest.TestCase):
    """A client retired by a loop change is closed, not dropped with its pool open."""

    def test_a_client_retired_by_a_loop_change_is_closed_by_aclose(self):
        import asyncio
        from app.memory.hindsight_backend import HindsightBackend

        backend = HindsightBackend()
        first = asyncio.run(self._use(backend))
        second = asyncio.run(self._use(backend))
        self.assertIsNot(first, second, "a new loop must get its own client")
        # the client built in __init__ belongs to no loop, so each new loop retires one
        self.assertEqual(len(backend._retired), 2)
        retired = list(backend._retired)
        asyncio.run(backend.aclose())
        for client in retired:
            self.assertTrue(client.is_closed)
        self.assertTrue(second.is_closed)
        self.assertEqual(backend._retired, [])

    @staticmethod
    async def _use(backend):
        return backend._client_for_loop()


class CaseSupportDefinition(unittest.TestCase):
    """Zero case support has to mean 'no supporting case', not 'no mechanism was extracted'."""

    def _score(self, mechanisms):
        from app.pipeline import Pipeline
        from app.pipeline import UnderstandOut
        from app.schemas import CaseMatch, Decision, Prediction
        understand = UnderstandOut(situation=_situation("A statutory four-day week.", []),
                                   decision=Decision(title="t", description="d"), mechanisms=mechanisms)
        prediction = Prediction(behavioural_response="x")
        matches = [CaseMatch(case_id="a", title="A", domain="d", score=0.75, transferability="high"),
                   CaseMatch(case_id="b", title="B", domain="d", score=0.71, transferability="high")]
        components, confidence, breakdown, _baseline = Pipeline._score_confidence(
            understand, prediction, matches, TransferOut(), [], [])
        return components, breakdown

    def test_case_support_is_not_zero_when_no_mechanism_was_extracted(self):
        components, breakdown = self._score([])
        self.assertEqual(components["case_support"], 1.0)
        self.assertIn("no mechanisms extracted", breakdown)

    def test_case_support_stays_zero_when_mechanisms_do_not_overlap(self):
        components, _ = self._score(_mechs(["unrelated-slug"]))
        self.assertEqual(components["case_support"], 0.0)


class MemoryAnswerRefusal(unittest.TestCase):
    """A question with nothing recalled must say so, never let the model fill the gap."""

    def test_nothing_recalled_means_no_invented_fact(self):
        from app.main import answer_from_memory
        calls = []
        out = answer_from_memory("What is the budget ceiling?", [], lambda **k: calls.append(k))
        self.assertIsNotNone(out)
        self.assertIsNone(out["answer"])
        self.assertIn("nothing stored", out["note"])
        self.assertEqual(calls, [], "the model must not be called when nothing was recalled")

    def test_recalled_memory_goes_to_the_model(self):
        from app.main import answer_from_memory
        self.assertIsNone(answer_from_memory("What is the ceiling?", [object()], None))


class OutcomesAreAppendOnly(unittest.TestCase):
    """A verified outcome with its source is evidence: it cannot be rewritten or deleted."""

    def test_a_recorded_outcome_cannot_be_rewritten_or_deleted(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from app.store import Store

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(path=str(Path(tmp) / "t.sqlite"))
            scenario_id = store.create_scenario("A four-day week", "Introduce it", "context").scenario_id
            first = store.record_outcome(scenario_id, "an-1", "Output held in services.", True, "Ministry review, 2026")
            second = store.record_outcome(scenario_id, "an-1", "Two plants added overtime.", True, "Plant audit, 2026")
            self.assertNotEqual(first, second, "a second record appends, it does not overwrite")
            rows = {r["id"]: r for r in store.list_outcomes(scenario_id)}
            self.assertEqual(rows[first]["outcome"], "Output held in services.")
            conn = sqlite3.connect(str(Path(tmp) / "t.sqlite"))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE outcomes SET outcome = 'rewritten' WHERE id = ?", (first,))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM outcomes WHERE id = ?", (first,))
            conn.close()
            # the memory link is the one column that may still be set
            store.attach_outcome_memory(first, "outcome:out-test")
            self.assertEqual({r["id"]: r for r in store.list_outcomes(scenario_id)}[first]["memory_id"], "outcome:out-test")


class ConfidenceCalibration(unittest.TestCase):
    """Weights are a share of the evidence that exists, and a fresh decision is not charged for fields
    that cannot carry signal yet."""

    def test_weights_are_a_share_of_the_evidence_and_sum_to_one(self):
        from app.pipeline import WEIGHTS
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0, places=6)
        self.assertGreater(WEIGHTS["case_support"], 0)
        self.assertGreater(WEIGHTS["verified_lessons"], 0)

    def test_a_fresh_decision_is_not_charged_for_unverified_claims(self):
        from app.pipeline import Pipeline, UnderstandOut
        from app.schemas import CaseMatch, Decision, ImpactItem, Level, Prediction
        understand = UnderstandOut(situation=_situation("A four-day week.", ["economic", "cultural"]),
                                   decision=Decision(title="t", description="d"))
        prediction = Prediction(behavioural_response="x",
                                impacts=[ImpactItem(group="workers", level=Level.GROUP)])
        matches = [CaseMatch(case_id="a", title="A", domain="d", score=0.7, transferability="high")]
        components, confidence, breakdown, _baseline = Pipeline._score_confidence(
            understand, prediction, matches, TransferOut(), [], [])
        self.assertEqual(components["verified_claims"], 0.0)
        self.assertGreater(confidence, 0.15, "a fresh decision must not be pinned to the floor")
        self.assertIn("baseline", breakdown)


class InputValidation(unittest.TestCase):
    """Empty and over-long input must fail fast with a readable message, not a stack trace or a spinner."""

    def test_empty_input_is_refused_with_a_readable_message(self):
        import asyncio
        from fastapi import HTTPException
        from app.main import create_scenario
        from app.schemas import ScenarioCreate
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(create_scenario(ScenarioCreate.model_construct(title="", decision="Introduce a four-day week", context="ctx")))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("title", str(caught.exception.detail))

    def test_over_long_input_is_refused_and_names_the_limit(self):
        import asyncio
        from fastapi import HTTPException
        from app.main import MAX_FIELD, create_scenario
        from app.schemas import ScenarioCreate
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(create_scenario(ScenarioCreate.model_construct(title="A title", decision="d" * (MAX_FIELD + 10), context="ctx")))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn(str(MAX_FIELD), str(caught.exception.detail))

    def test_a_provider_failure_surfaces_as_a_readable_error(self):
        import asyncio
        from fastapi import HTTPException
        import app.main as main
        from app.llm import LLMError
        from app.schemas import Scenario

        class FailingPipeline:
            async def analyse(self, *a, **k):
                raise LLMError("provider returned 429 for three attempts")

        original = main.pipeline
        main.pipeline = FailingPipeline()
        try:
            scenario = Scenario.model_construct(scenario_id="sc-test", title="t", decision="d", context="c",
                                                created_at=__import__("datetime").datetime.now())
            main.store.get_scenario = lambda sid: scenario
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(main.analyse("sc-test"))
            self.assertEqual(caught.exception.status_code, 502)
            self.assertIn("429", str(caught.exception.detail))
        finally:
            main.pipeline = original


class OffDomainGuard(unittest.TestCase):
    """A single rare mechanism is not a precedent on its own.

    A cordon-charge question that names the measurement-gaming mechanism used to admit the Wells
    Fargo accounts case: one shared mechanism, almost no wording overlap, an unrelated domain.
    """

    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        cls.bench = json.loads(BENCH_FILE.read_text())

    def test_one_rare_mechanism_does_not_admit_an_off_domain_case(self):
        row = next(r for r in self.bench["queries"] if "charge" in r["query"].lower())
        got = [m.case_id for m in retrieve(
            self.cases,
            decision_text="Charge drivers a daily fee to enter the city centre and spend the money on buses",
            situation=_situation(row["context"], row["dimensions"]),
            mechanisms=_mechs(["measurement-gaming", "congestion-pricing"]),
            limit=5,
        )]
        self.assertNotIn("us-wells-fargo-2016", got, f"off-domain case returned: {got}")
        self.assertTrue(any(case_id.startswith(("gbr-", "uk-", "sg-", "mx-")) for case_id in got),
                        f"no congestion case in the results: {got}")

    def test_a_single_mechanism_without_wording_overlap_is_not_enough(self):
        dims = self.bench["queries"][0]["dimensions"]
        got = retrieve(self.cases, decision_text="standardise the colour of postboxes across Belgium",
                       situation=_situation("A national postal service", dims),
                       mechanisms=_mechs(["norm-enforcement"]), limit=3)
        self.assertEqual([m.case_id for m in got], [], "a single shared mechanism admitted an unrelated case")
