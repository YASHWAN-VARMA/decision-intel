"""Hindsight backend, over its documented REST API.

Endpoints (verified against a running 1.3.2 server):
  POST /v1/default/banks/{bank}/memories            retain one or more items
  POST /v1/default/banks/{bank}/memories/recall     multi-strategy recall
  POST /v1/default/banks/{bank}/reflect             agentic reflection (needs a roomier model)
  GET  /health, GET /v1/version
The Python client is not used: its timeout handling raises "Timeout context manager should be
used inside a task" under an async server, so the app talks to the same documented endpoints
directly with httpx.
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx

from ..config import settings
from ..schemas import MemoryRef
from .base import MemoryUnavailable


def _to_ref(item: Any) -> MemoryRef | None:
    if not isinstance(item, dict):
        return None
    text = item.get("text") or item.get("content") or item.get("memory")
    memory_id = item.get("id") or item.get("memory_id")
    if not text or not memory_id:
        return None
    scores = item.get("scores") or {}
    score = item.get("score") or (scores.get("final") if isinstance(scores, dict) else 0) or 0.0
    try:
        score = float(score)
    except (TypeError, ValueError):
        score = 0.0
    metadata = item.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    else:
        metadata = dict(metadata)
    if item.get("document_id"):
        metadata.setdefault("document_id", str(item["document_id"]))
    return MemoryRef(
        memory_id=str(memory_id), backend="hindsight",
        kind=str(item.get("type") or item.get("fact_type") or "memory"),
        text=str(text), score=score,
        source=str(metadata.get("source") or item.get("context") or ""),
        metadata={str(k): str(v) for k, v in metadata.items()},
    )


def _auth_headers() -> dict[str, str]:
    key = (settings.hindsight_api_key or "").strip()
    return {"Authorization": f"Bearer {key}"} if key else {}


class HindsightBackend:
    name = "hindsight"

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(base_url=settings.hindsight_base_url.rstrip("/"),
                                         timeout=settings.hindsight_timeout_s, headers=_auth_headers())
        self._loop = None
        self._retired: list[httpx.AsyncClient] = []
        self._banks: set[str] = set()

    def _client_for_loop(self) -> httpx.AsyncClient:
        """An httpx client is bound to the loop that first used it. Under a restarted loop (tests,
        a reloading server, a second worker) the old client raises 'bound to a different event
        loop', so rebind per loop instead of holding one client for the process.

        Rebinding retires the old client rather than dropping it: a dropped AsyncClient keeps its
        connection pool open until it is garbage collected. This method is synchronous and may run in a
        loop that is not the one the old client belongs to, so it cannot await aclose() here; the retired
        clients are kept and closed in aclose().
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return self._client
        if self._loop is not loop:
            previous = self._client
            self._client = httpx.AsyncClient(base_url=settings.hindsight_base_url.rstrip("/"),
                                             timeout=settings.hindsight_timeout_s, headers=_auth_headers())
            self._loop = loop
            if previous is not None:
                self._retired.append(previous)
        return self._client

    async def _post(self, path: str, payload: dict) -> dict:
        resp = await self._client_for_loop().post(path, json=payload)
        if resp.status_code >= 400:
            raise MemoryUnavailable(f"{path} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    # --- health ---
    async def ahealth(self) -> dict:
        try:
            client = self._client_for_loop()
            resp = await client.get("/health")
            resp.raise_for_status()
            version = (await client.get("/v1/version")).json()
            return {"backend": "hindsight", "reachable": True,
                    "version": str(version.get("api_version", ""))[:40],
                    "base_url": settings.hindsight_base_url}
        except Exception as exc:
            return {"backend": "hindsight", "reachable": False, "error": str(exc)[:200],
                    "base_url": settings.hindsight_base_url}

    def health(self) -> dict:
        try:
            resp = httpx.get(f"{settings.hindsight_base_url.rstrip('/')}/health", timeout=5, headers=_auth_headers())
            ok = resp.status_code == 200
            version = httpx.get(f"{settings.hindsight_base_url.rstrip('/')}/v1/version", timeout=5, headers=_auth_headers()).json()
            return {"backend": "hindsight", "reachable": ok, "version": str(version.get("api_version", ""))[:40],
                    "base_url": settings.hindsight_base_url}
        except Exception as exc:
            return {"backend": "hindsight", "reachable": False, "error": str(exc)[:200],
                    "base_url": settings.hindsight_base_url}

    # --- banks ---
    async def aensure_bank(self, bank_id: str, mission: str = "") -> None:
        """PUT creates the bank; recall against a bank that was never created returns 404."""
        if bank_id in self._banks:
            return
        try:
            resp = await self._client_for_loop().put(f"/v1/default/banks/{bank_id}", json={"mission": mission})
            if resp.status_code >= 400:
                raise MemoryUnavailable(f"bank create {bank_id} -> {resp.status_code}: {resp.text[:200]}")
        except MemoryUnavailable:
            raise
        except Exception as exc:
            raise MemoryUnavailable(f"bank create {bank_id} failed: {exc}") from exc
        self._banks.add(bank_id)

    def ensure_bank(self, bank_id: str, mission: str = "") -> None:
        if bank_id in self._banks:
            return
        try:
            resp = httpx.put(f"{settings.hindsight_base_url.rstrip('/')}/v1/default/banks/{bank_id}",
                             json={"mission": mission}, timeout=10, headers=_auth_headers())
            if resp.status_code < 400:
                self._banks.add(bank_id)
        except Exception:
            return

    # --- writes ---
    async def aretain(self, *, bank_id: str, content: str, context: str, document_id: str | None = None,
                      metadata: dict[str, str] | None = None, tags: list[str] | None = None,
                      timestamp: str | None = None) -> str:
        item: dict[str, Any] = {"content": content, "context": context}
        if document_id:
            item["document_id"] = document_id
        if metadata:
            item["metadata"] = {k: str(v) for k, v in metadata.items()}
        if tags:
            item["tags"] = tags
        if timestamp:
            item["timestamp"] = timestamp
        try:
            data = await self._post(f"/v1/default/banks/{bank_id}/memories", {"items": [item], "async": False})
        except Exception as exc:
            raise MemoryUnavailable(f"retain failed: {exc}") from exc
        self._banks.add(bank_id)
        return str(data.get("operation_id") or data.get("bank_id") or "retained")

    def retain(self, **kwargs) -> str:
        raise MemoryUnavailable("use aretain in async code")

    async def amemory_ids_for_document(self, bank_id: str, document_id: str, limit: int = 200) -> list[str]:
        """Hindsight derives its own memory ids from a retained document; resolve them for display.

        The list is paginated and the bank keeps growing, so an outcome retained a minute ago can sit
        past the first page. Walk pages until the document's ids are found or the bank is exhausted,
        with a guard that stops if a page returns nothing new (an offset the server ignores).
        """
        found: list[str] = []
        offset = 0
        seen_first = None
        for _ in range(25):
            try:
                data = await self._post(
                    f"/v1/default/banks/{bank_id}/memories/list?limit={limit}&offset={offset}", {})
            except Exception:
                return found
            items = data.get("items") or data.get("memories") or []
            if not items:
                break
            first = str(items[0].get("id") or "")
            if first and first == seen_first:
                break                      # the server ignored offset; do not loop forever
            seen_first = first
            found.extend(str(i.get("id")) for i in items
                         if str(i.get("document_id")) == document_id and i.get("id"))
            if len(items) < limit:
                break
            offset += limit
        return found

    async def amemories(self, *, bank_id: str, limit: int = 100) -> list[dict]:
        """The stored memories themselves, newest first as the service returns them. Read-only."""
        resp = await self._client_for_loop().get(f"/v1/default/banks/{bank_id}/memories/list?limit={limit}")
        if resp.status_code >= 400:
            raise MemoryUnavailable(f"list failed: {resp.status_code}")
        data = resp.json()
        return list(data.get("items") or data.get("memories") or [])

    async def abank_is_empty(self, bank_id: str) -> bool | None:
        """True when the bank holds no memories, False when it holds some, None when we could not
        tell. Callers use this to catch a store that lost its data while a local log still claims
        the documents are in."""
        try:
            resp = await self._client_for_loop().get(f"/v1/default/banks/{bank_id}/memories/list?limit=1")
            if resp.status_code >= 400:
                return None
            data = resp.json()
        except Exception:
            return None
        items = data.get("items") or data.get("memories") or []
        return len(items) == 0

    # --- reads ---
    async def arecall(self, *, bank_id: str, query: str, tags: list[str] | None = None,
                      max_tokens: int = 3000) -> list[MemoryRef]:
        payload: dict[str, Any] = {"query": query, "budget": "mid", "max_tokens": max_tokens}
        if tags:
            payload["tags"] = tags
        try:
            data = await self._post(f"/v1/default/banks/{bank_id}/memories/recall", payload)
        except Exception as exc:
            if "404" in str(exc):
                return []  # the bank does not exist yet: no memories, not an error
            raise MemoryUnavailable(f"recall failed: {exc}") from exc
        items = data.get("results") or data.get("memories") or []
        return [ref for ref in (_to_ref(i) for i in items) if ref is not None]

    def recall(self, *, bank_id: str, query: str, tags: list[str] | None = None,
               max_tokens: int = 3000) -> list[MemoryRef]:
        payload: dict[str, Any] = {"query": query, "budget": "mid", "max_tokens": max_tokens}
        if tags:
            payload["tags"] = tags
        resp = httpx.post(f"{settings.hindsight_base_url.rstrip('/')}/v1/default/banks/{bank_id}/memories/recall",
                          json=payload, timeout=settings.hindsight_timeout_s, headers=_auth_headers())
        resp.raise_for_status()
        return [ref for ref in (_to_ref(i) for i in resp.json().get("results", [])) if ref is not None]

    async def areflect(self, *, bank_id: str, query: str) -> dict:
        return await self._post(f"/v1/default/banks/{bank_id}/reflect",
                                {"query": query, "budget": "low", "max_tokens": 700})

    def reflect(self, *, bank_id: str, query: str) -> dict:
        raise MemoryUnavailable("use areflect in async code")

    async def aclose(self) -> None:
        """Close the live client and every client retired by a loop change."""
        clients = [self._client] + self._retired
        self._retired = []
        for client in clients:
            if client is None:
                continue
            try:
                await client.aclose()
            except Exception:
                # a client whose loop is already gone cannot be closed; nothing is left to leak
                continue
