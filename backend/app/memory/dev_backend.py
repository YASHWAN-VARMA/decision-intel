"""Development memory backend.

Used only when Hindsight cannot be reached (tests, offline work). It is labelled
backend="dev" everywhere it surfaces, so no screen ever claims this is Hindsight.
Retrieval is TF-IDF over stored text: real retrieval, much weaker than Hindsight's
four-way search plus consolidation.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

from ..retrieval import _tfidf_vectors, _cosine, tokens
from ..schemas import MemoryRef
from .base import MemoryBackend


class DevBackend:
    name = "dev"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS dev_memories(
                       id TEXT PRIMARY KEY, bank TEXT, content TEXT, context TEXT,
                       metadata TEXT, tags TEXT, created_at REAL)"""
            )

    def health(self) -> dict:
        return {"backend": "dev", "reachable": True, "version": "dev-adapter",
                "note": "Temporary development adapter. Not Hindsight."}

    def ensure_bank(self, bank_id: str, mission: str) -> None:
        return None

    def retain(self, *, bank_id: str, content: str, context: str, document_id: str | None = None,
               metadata: dict[str, str] | None = None, tags: list[str] | None = None,
               timestamp: str | None = None) -> str:
        memory_id = document_id or f"dev-{uuid.uuid4().hex[:12]}"
        with self._conn() as conn:
            conn.execute("DELETE FROM dev_memories WHERE id = ?", (memory_id,))
            conn.execute(
                "INSERT INTO dev_memories(id, bank, content, context, metadata, tags, created_at) VALUES (?,?,?,?,?,?,?)",
                (memory_id, bank_id, content, context, json.dumps(metadata or {}), json.dumps(tags or []), time.time()),
            )
        return memory_id

    def memories(self, *, bank_id: str, limit: int = 100) -> list[dict]:
        """The stored items themselves, for the read-only 'what I remember' list."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM dev_memories WHERE bank = ? ORDER BY created_at DESC LIMIT ?", (bank_id, limit)
            ).fetchall()
        return [{"id": r["id"], "text": r["content"], "metadata": json.loads(r["metadata"] or "{}")} for r in rows]

    def recall(self, *, bank_id: str, query: str, tags: list[str] | None = None,
               max_tokens: int = 3000) -> list[MemoryRef]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM dev_memories WHERE bank = ?", (bank_id,)).fetchall()
        if not rows:
            return []
        wanted = set(tags or [])
        corpus = [tokens(r["content"] + " " + (r["context"] or "")) for r in rows]
        vectors, _ = _tfidf_vectors([tokens(query)] + corpus)
        query_vec, doc_vecs = vectors[0], vectors[1:]
        scored = []
        for row, vec in zip(rows, doc_vecs):
            row_tags = set(json.loads(row["tags"] or "[]"))
            if wanted and not (wanted & row_tags):
                continue
            scored.append((_cosine(query_vec, vec), row))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        refs: list[MemoryRef] = []
        for score, row in scored[:8]:
            if score <= 0.01:
                continue
            metadata = json.loads(row["metadata"] or "{}")
            refs.append(MemoryRef(memory_id=row["id"], backend="dev", kind="memory",
                                  text=row["content"][:1200], score=round(score, 4),
                                  source=metadata.get("source", ""), metadata=metadata))
        return refs

    def reflect(self, *, bank_id: str, query: str) -> dict:
        refs = self.recall(bank_id=bank_id, query=query)
        return {"answer": "dev backend has no reflect loop", "citations": [r.memory_id for r in refs]}
