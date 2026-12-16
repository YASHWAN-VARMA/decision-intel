"""Memory interface. Hindsight is the production backend; the dev backend exists only for tests."""
from __future__ import annotations

from typing import Protocol

from ..schemas import MemoryRef


class MemoryUnavailable(RuntimeError):
    pass


class MemoryBackend(Protocol):
    name: str

    def health(self) -> dict: ...

    def ensure_bank(self, bank_id: str, mission: str) -> None: ...

    def retain(self, *, bank_id: str, content: str, context: str, document_id: str | None = None,
               metadata: dict[str, str] | None = None, tags: list[str] | None = None,
               timestamp: str | None = None) -> str: ...

    def recall(self, *, bank_id: str, query: str, tags: list[str] | None = None,
               max_tokens: int = 3000) -> list[MemoryRef]: ...

    def reflect(self, *, bank_id: str, query: str) -> dict: ...
