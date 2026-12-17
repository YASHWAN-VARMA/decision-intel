"""LLM access with a strict JSON contract, bounded retries, and an optional second provider.

The LLM does language understanding and synthesis only. Every call names the stage it serves,
validates the reply against a Pydantic model, and retries once with the validation error attached.
Retrieval, scoring, diffing and revision maths live in Python, not here.

Transient provider failures (429 rate limits and 5xx) get two retries with exponential backoff and
jitter, inside a per-stage time budget that is shorter than the pipeline's stage timeout. If the
primary provider still refuses after those retries, the same stage is retried once on the configured
fallback provider, with the same schema validation. The result records which provider answered, so
the run trace shows a fallback instead of leaving it to guesswork.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
from typing import Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .config import settings

T = TypeVar("T", bound=BaseModel)

MAX_RETRIES = 3          # three retries after the first attempt: a per-minute window needs the third
BACKOFF_BASE_S = 0.8     # 0.8s, then 1.6s
BACKOFF_CAP_S = 4.0      # ordinary errors
JITTER_S = 0.4
# A 429 on a per-minute cap needs to outlast the window, not 2 seconds. These govern that path.
RATE_LIMIT_WAIT_S = 22.0   # first wait after a 429 without a usable Retry-After
RATE_LIMIT_CAP_S = 65.0    # never sleep longer than one full minute window
STAGE_BUDGET_S = 170.0     # must stay under the pipeline's stage timeout, and fit one 429 wait
_pace_lock: asyncio.Lock | None = None
_last_call_at: float = 0.0
_last_rate_limit_at: float = 0.0   # when a 429 was last seen, so the next call can wait the window out

DEFAULT_MODELS = {"gemini": "gemini-3.5-flash-lite", "groq": "openai/gpt-oss-20b"}
BASE_URLS = {"gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
             "groq": "https://api.groq.com/openai/v1"}


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """No usable model credentials. The API surfaces this as 503, never as fake analysis."""


def probe_key(provider: str, key: str, model: str, timeout: float = 15.0) -> tuple[str, str]:
    """Ask the provider whether this key works, once, before the app serves anything.

    Returns ("ok" | "rejected" | "unknown", detail). A rejected key is otherwise invisible until a
    question arrives in a room, where it surfaces as a 503 instead of a startup message.
    """
    if not key:
        return "rejected", "no key"
    try:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            response = httpx.post(url, timeout=timeout,
                                  headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                                  json={"contents": [{"role": "user", "parts": [{"text": "ping"}]}],
                                        "generationConfig": {"maxOutputTokens": 8}})
        else:
            response = httpx.get(f"{BASE_URLS.get(provider, '')}/models", timeout=timeout,
                                 headers={"Authorization": f"Bearer {key}"})
    except Exception as exc:
        return "unknown", f"could not check ({str(exc)[:120]})"
    if response.status_code in (401, 403):
        return "rejected", f"HTTP {response.status_code}"
    if response.status_code == 400 and "API key" in response.text:
        return "rejected", f"HTTP 400: {response.text[:120]}"
    if response.status_code >= 400:
        return "unknown", f"HTTP {response.status_code}: {response.text[:120]}"
    return "ok", f"HTTP {response.status_code}"


def key_var() -> str:
    """The env var this provider reads its key from, named the way the user must type it."""
    return "GEMINI_API_KEY" if settings.llm_provider == "gemini" else "GROQ_API_KEY"


def missing_key_message() -> str:
    from .config import PROJECT_DIR
    return (f"{key_var()} is empty, so there is no model to call. Add this line to {PROJECT_DIR / '.env'} "
            f"and restart the backend:  {key_var()}=<your key>")


class LLMRateLimited(LLMError):
    """The provider kept refusing with 429 or 5xx after the allowed retries."""


class LLMTimeout(LLMError):
    """The stage budget ran out before the provider answered."""


class LLMResult(BaseModel):
    model: str
    provider: str
    latency_ms: int
    repaired: bool = False
    retries: int = 0
    fell_back: bool = False
    raw: str = ""


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def _extract_json(text: str) -> dict | list:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    array_match = re.search(r"\[.*\]", text, re.S)
    if array_match:
        try:
            return json.loads(array_match.group(0))
        except json.JSONDecodeError:
            pass
    match = _JSON_BLOCK.search(text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise LLMError(f"model returned unparseable JSON: {exc}") from exc
    raise LLMError("model returned no JSON object")


def _coerce(payload, schema: Type[BaseModel]):
    """A model sometimes returns the bare list the schema wraps. Accept it."""
    if not isinstance(payload, list):
        return payload
    list_fields = [name for name, field in schema.model_fields.items()
                   if getattr(field.annotation, "__origin__", None) is list]
    if len(list_fields) == 1:
        return {list_fields[0]: payload}
    return payload


class LLM:
    """One or two providers (Gemini, Groq; both OpenAI-compatible), one call shape."""

    def __init__(self) -> None:
        # built from settings, so a missing key is this instance's problem; instances assembled
        # by hand (tests, a caller with its own routes) are left alone
        self._from_settings = True
        self.provider = settings.llm_provider
        self._model: str | None = settings.llm_model or None
        self._timeout = settings.llm_timeout_s
        self.routes = [self._route(settings.llm_provider, settings.llm_model or DEFAULT_MODELS.get(settings.llm_provider, ""),
                                   settings.llm_key)]
        fallback = (settings.llm_fallback_provider or "").strip().lower()
        if fallback and fallback != settings.llm_provider and settings.fallback_key:
            self.routes.append(self._route(fallback, settings.llm_fallback_model or DEFAULT_MODELS.get(fallback, ""),
                                           settings.fallback_key))

    def _route(self, provider: str, model: str, key: str) -> dict:
        base_url = (settings.llm_base_url.rstrip("/") if provider == settings.llm_provider and settings.llm_base_url
                    else BASE_URLS.get(provider, ""))
        return {
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "key": key,
            # Gemini's own surface takes the key in a header and accepts both key shapes; the
            # OpenAI-compatible one only takes it as a Bearer token, which the newer AI Studio
            # auth keys are refused with (400 "Invalid Auth key"). Kept for the fallback below.
            "native_url": "https://generativelanguage.googleapis.com/v1beta" if provider == "gemini" else "",
            # an empty key makes "Bearer " an illegal header value, which surfaces as an opaque
            # transport error; leave the header off and let the key check name the variable
            "client": httpx.AsyncClient(base_url=base_url, timeout=self._timeout,
                                        headers={"Authorization": f"Bearer {key}"} if key else {}),
        }

    @property
    def model(self) -> str:
        return self.routes[0]["model"] or "(unresolved)"

    @property
    def fallback(self) -> dict | None:
        return self.routes[1] if len(self.routes) > 1 else None

    async def resolve_model(self, route: dict | None = None) -> str:
        """Pick a model the account can actually call, rather than trusting a hardcoded name."""
        route = route or self.routes[0]
        if route["model"]:
            return route["model"]
        if getattr(self, "_from_settings", False) and not settings.llm_configured:
            raise LLMUnavailable(missing_key_message())
        try:
            resp = await route["client"].get("/models")
            resp.raise_for_status()
            available = [m.get("id", "") for m in resp.json().get("data", [])]
        except Exception:
            available = []
        if not available and route.get("native_url") and route.get("key"):
            # the compatible surface can refuse the key; the native one lists the same models
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.get(f"{route['native_url']}/models",
                                            headers={"x-goog-api-key": route["key"]})
                    resp.raise_for_status()
                    available = [m.get("name", "") for m in resp.json().get("models", [])]
            except Exception:
                available = []
        if not available:
            raise LLMUnavailable(f"could not list models at {route['base_url']} and no model is set")
        # Gemini's OpenAI layer lists ids as "models/<name>"; compare on the bare name.
        bare = {item.split("/")[-1]: item for item in available}
        for candidate in (DEFAULT_MODELS.get(route["provider"], ""), "gemini-3.5-flash", "gemini-2.5-flash",
                          "openai/gpt-oss-20b", "llama-3.3-70b-versatile"):
            if candidate and candidate in bare:
                route["model"] = bare[candidate]
                return route["model"]
        chat_capable = [m for m in available if "whisper" not in m and "tts" not in m and "guard" not in m]
        if not chat_capable:
            raise LLMUnavailable("the key has no chat models available")
        route["model"] = chat_capable[0]
        return route["model"]

    async def json(
        self,
        *,
        stage: str,
        system: str,
        user: str,
        schema: Type[T],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        budget_s: float | None = None,
    ) -> tuple[T, LLMResult]:
        if getattr(self, "_from_settings", False) and not settings.llm_configured:
            raise LLMUnavailable(missing_key_message())
        started = time.perf_counter()
        budget = budget_s if budget_s is not None else STAGE_BUDGET_S
        last_error: LLMError | None = None
        for index, route in enumerate(self.routes):
            deadline = time.perf_counter() + budget
            try:
                parsed, result = await self._json_on(
                    route, stage=stage, system=system, user=user, schema=schema, temperature=temperature,
                    max_tokens=max_tokens, deadline=deadline, fell_back=index > 0)
            except LLMRateLimited as exc:
                last_error = exc
                if index + 1 < len(self.routes):
                    continue
                raise
            except LLMError as exc:
                # a 5xx that survived its retries is the same class of transient failure
                if "provider error 5" in str(exc) and index + 1 < len(self.routes):
                    last_error = exc
                    continue
                raise
            result.latency_ms = int((time.perf_counter() - started) * 1000)
            return parsed, result
        raise last_error or LLMError("no provider could serve this stage")

    async def text(self, *, stage: str, system: str, user: str, temperature: float = 0.2,
                   max_tokens: int = 700, budget_s: float | None = None) -> tuple[str, LLMResult]:
        """One plain-text answer, on the same pacing and retry path as the JSON calls."""
        if getattr(self, "_from_settings", False) and not settings.llm_configured:
            raise LLMUnavailable(missing_key_message())
        started = time.perf_counter()
        budget = budget_s if budget_s is not None else STAGE_BUDGET_S
        last_error: LLMError | None = None
        for index, route in enumerate(self.routes):
            deadline = time.perf_counter() + budget
            try:
                model = await self.resolve_model(route)
                content, retries = await self._complete(route, model, system, user, temperature, max_tokens, deadline)
            except LLMRateLimited as exc:
                last_error = exc
                if index + 1 < len(self.routes):
                    continue
                raise
            except LLMError as exc:
                if "provider error 5" in str(exc) and index + 1 < len(self.routes):
                    last_error = exc
                    continue
                raise
            return content, LLMResult(model=model, provider=route["provider"],
                                      latency_ms=int((time.perf_counter() - started) * 1000),
                                      retries=retries, fell_back=index > 0, raw=content[:2000])
        raise last_error or LLMError("no provider could serve this stage")

    async def _json_on(self, route: dict, *, stage: str, system: str, user: str, schema: Type[T],
                       temperature: float, max_tokens: int, deadline: float, fell_back: bool) -> tuple[T, LLMResult]:
        model = await self.resolve_model(route)
        user = f"{user}\n\nReply with one JSON object only. Top-level keys: {', '.join(schema.model_fields)}."
        raw, retries = await self._complete(route, model, system, user, temperature, max_tokens, deadline)
        repaired = False
        last_error: Exception | None = None
        # Three attempts in total: the first as asked, then two repairs at temperature 0 with a shorter
        # answer and no prose. A malformed or truncated reply is the commonest way a stage degrades, and
        # one more deterministic attempt costs a few seconds where a degraded run costs the whole panel.
        for attempt in range(3):
            try:
                parsed = schema.model_validate(_coerce(_extract_json(raw), schema))
                return parsed, LLMResult(model=model, provider=route["provider"], latency_ms=0, repaired=repaired,
                                         retries=retries, fell_back=fell_back, raw=raw[:2000])
            except (ValidationError, LLMError) as exc:
                last_error = exc
                if attempt == 2:
                    break
                repaired = True
                repair_user = (
                    f"{user}\n\nYour previous reply was unusable ({str(exc)[:200]}). "
                    f"Reply again with ONE valid JSON object and nothing else: no prose, no code fences, "
                    f"no commentary before or after it. Same keys, but at most half the detail: shorter "
                    f"strings, fewer list items."
                )
                raw, more = await self._complete(route, model, system, repair_user, 0.0, max_tokens, deadline)
                retries += more
        raise LLMError(f"stage '{stage}' failed schema validation three times: {last_error}") from last_error


    @staticmethod
    def _retry_after(response: httpx.Response | None) -> float | None:
        """The wait the provider asked for, when it sent one we can honour."""
        if response is None:
            return None
        for header in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
            raw = (response.headers.get(header) or "").strip().rstrip("s")
            try:
                suggested = float(raw)
            except ValueError:
                continue
            if 0 < suggested <= RATE_LIMIT_CAP_S:
                return suggested
        return None

    @classmethod
    def _retry_wait(cls, retries: int, response: httpx.Response | None, rate_limited: bool = False) -> float:
        """Wait long enough to be useful: a 429 has to clear a per-minute window, so it waits for the
        provider's Retry-After when there is one, and otherwise backs off from RATE_LIMIT_WAIT_S."""
        asked = cls._retry_after(response)
        if asked is not None:
            return min(RATE_LIMIT_CAP_S, asked + random.uniform(0, JITTER_S))
        if rate_limited:
            wait = RATE_LIMIT_WAIT_S * (2 ** (retries - 1))
            return min(RATE_LIMIT_CAP_S, wait) + random.uniform(0, JITTER_S)
        return min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** (retries - 1))) + random.uniform(0, JITTER_S)

    @staticmethod
    async def _pace() -> None:
        """At most one provider call every settings.llm_min_interval_s, process-wide.

        The pipeline makes several calls in quick succession; without this a live run trips the
        per-minute cap and every stage after the first degrades. Pacing costs a few seconds per
        run and removes that failure mode entirely.
        """
        global _pace_lock, _last_call_at, _last_rate_limit_at
        interval = max(0.0, float(getattr(settings, "llm_min_interval_s", 0.0) or 0.0))
        if interval <= 0 and not _last_rate_limit_at:
            return
        if _pace_lock is None:
            _pace_lock = asyncio.Lock()
        async with _pace_lock:
            now = time.perf_counter()
            wait = (_last_call_at + interval) - now
            if wait > 0:
                await asyncio.sleep(wait)
            if _last_rate_limit_at:
                # A 429 a moment ago means the per-minute window is still open. Waiting it out here is
                # cheaper than walking the next stage into the same cap and degrading it too.
                left = RATE_LIMIT_WAIT_S - (time.perf_counter() - _last_rate_limit_at)
                if left > 0:
                    await asyncio.sleep(min(left, RATE_LIMIT_CAP_S))
                _last_rate_limit_at = 0.0
            _last_call_at = time.perf_counter()

    async def _complete(self, route: dict, model: str, system: str, user: str, temperature: float, max_tokens: int,
                        deadline: float) -> tuple[str, int]:
        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        retries = 0
        native_tried = False
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 1.0:
                raise LLMTimeout(f"stage budget of {STAGE_BUDGET_S:.0f}s ran out before the provider answered")
            await self._pace()
            if route.get("native_only"):
                # this key was already refused by the compatible surface; do not ask again
                return await self._gemini_native(route, model, system, user, temperature, max_tokens, deadline)
            try:
                resp = await route["client"].post("/chat/completions", json=payload,
                                                  timeout=min(self._timeout, remaining))
            except httpx.HTTPError as exc:
                if retries >= MAX_RETRIES:
                    raise LLMError(f"transport error after {retries} retries: {str(exc)[:160]}") from exc
                retries += 1
                await asyncio.sleep(self._retry_wait(retries, None))
                continue
            if resp.status_code == 401:
                if route.get("native_url") and route.get("key") and not native_tried:
                    native_tried = True
                    route["native_only"] = True
                    return await self._gemini_native(route, model, system, user, temperature, max_tokens, deadline)
                raise LLMUnavailable(f"the {route['provider']} key was rejected (401)")
            if resp.status_code == 429 or resp.status_code >= 500:
                reason = "rate limited (429)" if resp.status_code == 429 else f"provider error {resp.status_code}"
                if resp.status_code == 429 and self._retry_after(resp) is None:
                    # only when the provider gave no Retry-After: if it told us when to come back, the
                    # retry below already honours that and a second wait would only slow the run down
                    global _last_rate_limit_at
                    _last_rate_limit_at = time.perf_counter()
                if retries >= MAX_RETRIES:
                    if resp.status_code == 429:
                        raise LLMRateLimited(f"{route['provider']}: {reason} after {retries} retries")
                    raise LLMError(f"{route['provider']}: {reason} after {retries} retries")
                retries += 1
                wait = self._retry_wait(retries, resp, rate_limited=resp.status_code == 429)
                if time.perf_counter() + wait >= deadline - 1.0:
                    raise LLMRateLimited(f"{route['provider']}: {reason}; retry {retries} would not fit the stage budget")
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400:
                # An AI Studio auth key (AQ....) is refused here with 400 "Invalid Auth key" even
                # though the same key works on Gemini's own endpoint. Try that once, then report.
                if route.get("native_url") and route.get("key") and not native_tried:
                    native_tried = True
                    route["native_only"] = True
                    return await self._gemini_native(route, model, system, user, temperature, max_tokens, deadline)
                raise LLMError(f"LLM error {resp.status_code}: {resp.text[:400]}")
            body = resp.json()
            try:
                return body["choices"][0]["message"]["content"] or "", retries
            except (KeyError, IndexError) as exc:
                raise LLMError(f"unexpected LLM response shape: {str(body)[:300]}") from exc

    async def _gemini_native(self, route: dict, model: str, system: str, user: str, temperature: float,
                             max_tokens: int, deadline: float) -> tuple[str, int]:
        """One call on Gemini's own endpoint, key in x-goog-api-key.

        Used when the OpenAI-compatible surface rejects the key. Both key shapes work here, which
        is why this is a fallback rather than a second provider.
        """
        url = f"{route['native_url']}/models/{model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        remaining = max(5.0, deadline - time.perf_counter())
        try:
            async with httpx.AsyncClient(timeout=min(self._timeout, remaining)) as client:
                resp = await client.post(url, json=payload,
                                         headers={"x-goog-api-key": route["key"], "Content-Type": "application/json"})
        except httpx.HTTPError as exc:
            raise LLMError(f"transport error on the native Gemini endpoint: {str(exc)[:160]}") from exc
        if resp.status_code in (401, 403):
            raise LLMUnavailable(f"the gemini key was rejected ({resp.status_code}) by Gemini's own endpoint too")
        if resp.status_code == 429 or resp.status_code >= 500:
            raise LLMRateLimited(f"gemini native: provider error {resp.status_code}")
        if resp.status_code >= 400:
            raise LLMError(f"gemini native error {resp.status_code}: {resp.text[:400]}")
        body = resp.json()
        try:
            parts = body["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected gemini native response shape: {str(body)[:300]}") from exc
        return text, 0

    async def aclose(self) -> None:
        for route in self.routes:
            await route["client"].aclose()
