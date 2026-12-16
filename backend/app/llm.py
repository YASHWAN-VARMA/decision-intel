"""LLM access with a strict JSON contract.

The LLM does language understanding and synthesis only. Every call names the stage it
serves, validates the reply against a Pydantic model, and retries once with the validation
error attached. Retrieval, scoring, diffing and revision maths live in Python, not here.
"""
from __future__ import annotations

import json
import re
import time
from typing import Type, TypeVar

import asyncio

import httpx
from pydantic import BaseModel, ValidationError

from .config import settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """No usable model credentials. The API surfaces this as 503, never as fake analysis."""


class LLMResult(BaseModel):
    model: str
    provider: str
    latency_ms: int
    repaired: bool = False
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
    """One provider (Groq, OpenAI-compatible), one call shape."""

    def __init__(self) -> None:
        self.provider = settings.llm_provider
        self._model: str | None = settings.llm_model or None
        self._client = httpx.AsyncClient(
            base_url=settings.provider_base_url.rstrip("/"),
            timeout=settings.llm_timeout_s,
            headers={"Authorization": f"Bearer {settings.llm_key}"},
        )

    @property
    def model(self) -> str:
        return self._model or "(unresolved)"

    async def resolve_model(self) -> str:
        """Pick a model the account can actually call, rather than trusting a hardcoded name."""
        if self._model:
            return self._model
        if not settings.llm_configured:
            raise LLMUnavailable("no LLM API key configured (GROQ_API_KEY)")
        try:
            resp = await self._client.get("/models")
            resp.raise_for_status()
            available = [m.get("id", "") for m in resp.json().get("data", [])]
        except Exception:
            # some providers (Gemini's OpenAI layer) do not expose /models; use the configured name
            if settings.llm_model:
                self._model = settings.llm_model
                return self._model
            raise LLMUnavailable(f"could not list models at {settings.provider_base_url} and no LLM_MODEL is set")
        preferences = (
            ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash"]
            if self.provider == "gemini"
            else ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
        )
        for candidate in preferences:
            if candidate in available:
                self._model = candidate
                break
        if not self._model:
            chat_capable = [m for m in available if "whisper" not in m and "tts" not in m and "guard" not in m]
            if not chat_capable:
                raise LLMUnavailable("the key has no chat models available")
            self._model = chat_capable[0]
        return self._model

    async def json(
        self,
        *,
        stage: str,
        system: str,
        user: str,
        schema: Type[T],
        temperature: float = 0.2,
        max_tokens: int = 1500,
    ) -> tuple[T, LLMResult]:
        model = await self.resolve_model()
        started = time.perf_counter()
        user = f"{user}\n\nReply with one JSON object only. Top-level keys: {', '.join(schema.model_fields)}."
        raw = await self._complete(model, system, user, temperature, max_tokens)
        repaired = False
        try:
            parsed = schema.model_validate(_coerce(_extract_json(raw), schema))
        except (ValidationError, LLMError) as first_error:
            repaired = True
            repair_user = (
                f"{user}\n\nYour previous reply was unusable ({str(first_error)[:200]}). "
                f"Reply again with ONE valid JSON object, same keys, but at most half the detail: shorter strings, "
                f"fewer list items. No prose."
            )
            raw = await self._complete(model, system, repair_user, temperature, max_tokens)
            try:
                parsed = schema.model_validate(_coerce(_extract_json(raw), schema))
            except (ValidationError, LLMError) as exc:
                raise LLMError(f"stage '{stage}' failed schema validation twice: {exc}") from exc
        latency = int((time.perf_counter() - started) * 1000)
        return parsed, LLMResult(model=model, provider=self.provider, latency_ms=latency, repaired=repaired, raw=raw[:2000])

    async def _complete(self, model: str, system: str, user: str, temperature: float, max_tokens: int) -> str:
        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,

            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        last = ""
        for attempt in range(3):
            try:
                resp = await self._client.post("/chat/completions", json=payload)
            except httpx.HTTPError as exc:
                last = f"transport error: {exc}"
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code == 401:
                raise LLMUnavailable("the LLM key was rejected (401)")
            if resp.status_code == 429:
                last = "rate limited (429)"
                wait = 0.0
                reset = resp.headers.get("x-ratelimit-reset-tokens", "")
                for token in (reset, resp.headers.get("retry-after", "")):
                    token = token.strip().rstrip("s")
                    try:
                        wait = float(token)
                        break
                    except ValueError:
                        continue
                await asyncio.sleep(min(max(wait + 1.0, 5.0 * (attempt + 1)), 35.0))
                continue
            if resp.status_code >= 500:
                last = f"provider error {resp.status_code}"
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise LLMError(f"LLM error {resp.status_code}: {resp.text[:400]}")
            body = resp.json()
            try:
                return body["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError) as exc:
                raise LLMError(f"unexpected LLM response shape: {str(body)[:300]}") from exc
        raise LLMError(f"LLM unavailable after retries: {last}")


    async def aclose(self) -> None:
        await self._client.aclose()
