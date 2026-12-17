"""SQLite persistence: scenarios, analysis versions, memory ingest log, outcomes."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone

from .config import settings
from .schemas import Analysis, Scenario


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path=None) -> None:
        self.path = path or settings.db_path
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scenarios(
                    scenario_id TEXT PRIMARY KEY, title TEXT, decision TEXT, context TEXT,
                    created_at TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS analyses(
                    analysis_id TEXT PRIMARY KEY, scenario_id TEXT, version INTEGER,
                    created_at TEXT, payload TEXT);
                CREATE TABLE IF NOT EXISTS ingested(
                    document_id TEXT PRIMARY KEY, bank TEXT, ingested_at REAL);
                CREATE TABLE IF NOT EXISTS guidance(
                    id TEXT PRIMARY KEY,
                    scenario_id TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outcomes(
                    id TEXT PRIMARY KEY, scenario_id TEXT, analysis_id TEXT, outcome TEXT,
                    verified INTEGER, source TEXT, created_at TEXT);
                """
            )

    # --- scenarios ---
    def create_scenario(self, title: str, decision: str, context: str) -> Scenario:
        scenario = Scenario(scenario_id=f"sc-{uuid.uuid4().hex[:10]}", title=title, decision=decision,
                            context=context, created_at=datetime.now(timezone.utc),
                            updated_at=datetime.now(timezone.utc))
        with self._conn() as conn:
            conn.execute("INSERT INTO scenarios VALUES (?,?,?,?,?,?)",
                         (scenario.scenario_id, title, decision, context, _now(), _now()))
        return scenario

    def get_scenario(self, scenario_id: str) -> Scenario | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM scenarios WHERE scenario_id = ?", (scenario_id,)).fetchone()
        if not row:
            return None
        return Scenario(scenario_id=row["scenario_id"], title=row["title"], decision=row["decision"],
                        context=row["context"], created_at=row["created_at"], updated_at=row["updated_at"])

    def list_scenarios(self) -> list[Scenario]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM scenarios ORDER BY created_at DESC LIMIT 50").fetchall()
        return [Scenario(scenario_id=r["scenario_id"], title=r["title"], decision=r["decision"],
                         context=r["context"], created_at=r["created_at"], updated_at=r["updated_at"]) for r in rows]

    def touch_scenario(self, scenario_id: str) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE scenarios SET updated_at = ? WHERE scenario_id = ?", (_now(), scenario_id))

    # --- analyses ---
    def save_analysis(self, analysis: Analysis) -> None:
        with self._conn() as conn:
            conn.execute("INSERT OR REPLACE INTO analyses VALUES (?,?,?,?,?)",
                         (analysis.analysis_id, analysis.scenario_id, analysis.version,
                          analysis.created_at.isoformat(), analysis.model_dump_json()))

    def latest_analysis(self, scenario_id: str) -> Analysis | None:
        with self._conn() as conn:
            row = conn.execute("SELECT payload FROM analyses WHERE scenario_id = ? ORDER BY version DESC LIMIT 1",
                               (scenario_id,)).fetchone()
        return Analysis.model_validate_json(row["payload"]) if row else None

    def analysis_versions(self, scenario_id: str) -> list[Analysis]:
        with self._conn() as conn:
            rows = conn.execute("SELECT payload FROM analyses WHERE scenario_id = ? ORDER BY version ASC",
                                (scenario_id,)).fetchall()
        return [Analysis.model_validate_json(r["payload"]) for r in rows]

    # --- memory ingest log ---
    def already_ingested(self, document_id: str) -> bool:
        with self._conn() as conn:
            return conn.execute("SELECT 1 FROM ingested WHERE document_id = ?", (document_id,)).fetchone() is not None

    def mark_ingested(self, document_id: str, bank: str) -> None:
        with self._conn() as conn:
            conn.execute("INSERT OR REPLACE INTO ingested VALUES (?,?,?)", (document_id, bank, time.time()))

    def forget_ingested(self, bank: str) -> int:
        """Drop the log rows for one bank so the next run re-ingests. Used when the memory
        backend turns out to hold nothing while this log says the documents are in."""
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM ingested WHERE bank = ?", (bank,))
            return cur.rowcount or 0

    def ingested_count(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT count(*) FROM ingested").fetchone()[0]

    # --- outcomes ---
    def _ensure_outcome_memory_column(self) -> None:
        with self._conn() as conn:
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(outcomes)")}
            if "memory_id" not in columns:
                conn.execute("ALTER TABLE outcomes ADD COLUMN memory_id TEXT DEFAULT ''")

    def _ensure_outcome_guards(self) -> None:
        """A verified outcome with its source is evidence: the database refuses to rewrite or drop it.

        The only column that may change after insert is the memory link, which records where the
        lesson was stored. Predictions and lessons name the exact outcome id they learned from.
        """
        self._ensure_outcome_memory_column()
        with self._conn() as conn:
            conn.execute("CREATE TRIGGER IF NOT EXISTS outcomes_no_rewrite "
                         "BEFORE UPDATE OF outcome, verified, source ON outcomes "
                         "BEGIN SELECT RAISE(ABORT, 'recorded outcomes are append-only'); END")
            conn.execute("CREATE TRIGGER IF NOT EXISTS outcomes_no_delete BEFORE DELETE ON outcomes "
                         "BEGIN SELECT RAISE(ABORT, 'recorded outcomes are append-only'); END")

    def record_guidance(self, guidance_id: str, scenario_id: str, text: str, domain: str = "") -> None:
        """Keep Hindsight's reflection where the next analysis can read it without a recall.

        `domain` is what the reflection was learned from, so a later analysis can tell whether it bears
        on its own decision instead of inheriting whatever reflection happened to be written last.
        """
        self._ensure_guidance_domain()
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO guidance(id, scenario_id, text, created_at, domain) VALUES (?,?,?,?,?)",
                (guidance_id, scenario_id, text, _now(), domain or ""))

    def _ensure_guidance_domain(self) -> None:
        """Add the domain column to a database created before it existed."""
        with self._conn() as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(guidance)")}
            if "domain" not in columns:
                conn.execute("ALTER TABLE guidance ADD COLUMN domain TEXT")

    def latest_guidance(self, limit: int = 2, *, scenario_id: str | None = None,
                        domain: str | None = None) -> list[dict]:
        """Reflections that bear on this decision: this scenario's own first, then the same domain.

        Never the newest rows globally. A reflection learned from a road-pricing outcome is not an
        instruction for a labour-market decision, and carrying it there is how guidance leaks between
        unrelated scenarios.
        """
        self._ensure_guidance_domain()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, scenario_id, text, created_at, COALESCE(domain, '') AS domain "
                "FROM guidance ORDER BY created_at DESC").fetchall()
        rows = [dict(row) for row in rows]
        if scenario_id:
            same_scenario = [row for row in rows if row["scenario_id"] == scenario_id]
            if same_scenario:
                return same_scenario[:limit]
        if domain:
            return [row for row in rows if row["domain"] == domain][:limit]
        return []

    def record_outcome(self, scenario_id: str, analysis_id: str, outcome: str, verified: bool, source: str | None,
                       observed_at: str | None = None) -> str:
        self._ensure_outcome_guards()
        outcome_id = f"out-{uuid.uuid4().hex[:8]}"
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO outcomes(id, scenario_id, analysis_id, outcome, verified, source, created_at, memory_id) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (outcome_id, scenario_id, analysis_id, outcome, int(verified), source or "", _now(), ""))
            if observed_at:
                conn.execute("UPDATE outcomes SET created_at = ? WHERE id = ?", (observed_at, outcome_id))
        return outcome_id

    def attach_outcome_memory(self, outcome_id: str, memory_id: str) -> None:
        self._ensure_outcome_memory_column()
        with self._conn() as conn:
            conn.execute("UPDATE outcomes SET memory_id = ? WHERE id = ?", (memory_id, outcome_id))

    def list_outcomes(self, scenario_id: str | None = None) -> list[dict]:
        self._ensure_outcome_memory_column()
        query = "SELECT * FROM outcomes" + (" WHERE scenario_id = ?" if scenario_id else "") + " ORDER BY created_at DESC LIMIT 100"
        with self._conn() as conn:
            rows = conn.execute(query, ((scenario_id,) if scenario_id else ())).fetchall()
        return [dict(r) for r in rows]
