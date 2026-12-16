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
from app.retrieval import retrieve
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
        client = RetryPolicy._Client([RetryPolicy._Response(429, headers={"retry-after": "20"}),
                                      RetryPolicy._Response(429, headers={"retry-after": "20"})])
        llm = self._llm_with(client)
        started = time.perf_counter()
        route = llm.routes[0]
        content, retries = asyncio.run(
            LLM._complete(llm, route, "m", "s", "u", 0.0, 10, time.perf_counter() + 60))
        elapsed = time.perf_counter() - started
        self.assertEqual(retries, 2)
        self.assertIn("ok", content)
        self.assertLess(elapsed, 6.0, f"waited {elapsed:.1f}s for two retries")

    def test_persistent_rate_limit_raises_a_distinct_error(self):
        import asyncio, time
        from app.llm import LLM, LLMRateLimited
        client = RetryPolicy._Client([RetryPolicy._Response(429), RetryPolicy._Response(429), RetryPolicy._Response(429)])
        llm = self._llm_with(client)
        started = time.perf_counter()
        with self.assertRaises(LLMRateLimited) as caught:
            asyncio.run(LLM._complete(llm, llm.routes[0], "m", "s", "u", 0.0, 10, time.perf_counter() + 60))
        self.assertIn("rate limited (429) after 2 retries", str(caught.exception))
        self.assertEqual(client.calls, 3)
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

        primary = RetryPolicy._Client([RetryPolicy._Response(429) for _ in range(3)])
        fallback = OkClient([])
        llm = LLM.__new__(LLM)
        llm.provider = "gemini"
        llm._model = "test-model"
        llm._timeout = 30
        llm.routes = [self._route(primary, "gemini"), self._route(fallback, "groq")]

        parsed, result = asyncio.run(llm.json(stage="understand", system="s", user="u", schema=Tiny))
        self.assertEqual(parsed.ok, "yes")
        self.assertEqual(result.provider, "groq")
        self.assertTrue(result.fell_back)
        self.assertEqual(primary.calls, 3)
        self.assertEqual(fallback.calls, 1)

    def test_retry_wait_is_bounded(self):
        from app.llm import BACKOFF_CAP_S, JITTER_S, LLM
        for attempt in (1, 2, 3):
            wait = LLM._retry_wait(attempt, None)
            self.assertLessEqual(wait, BACKOFF_CAP_S + JITTER_S)
        class R:
            headers = {"retry-after": "20"}
        self.assertLessEqual(LLM._retry_wait(1, R()), BACKOFF_CAP_S + JITTER_S)

    def test_stage_trace_carries_retries(self):
        from app.schemas import StageTrace
        trace = StageTrace(stage="impact", label="Predicting", retries=2)
        self.assertEqual(trace.retries, 2)


if __name__ == "__main__":
    unittest.main()
