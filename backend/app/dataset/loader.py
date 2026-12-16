"""Load the curated case base. Adding a case means appending one JSON line."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ..config import settings
from ..schemas import Case

DATA_FILE = Path(settings.case_file)


@lru_cache(maxsize=1)
def load_cases() -> list[Case]:
    path = DATA_FILE if DATA_FILE.exists() else DATA_FILE.with_suffix(".jsonl")
    if not path.exists():
        return []
    cases: list[Case] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            cases.append(Case.model_validate(json.loads(line)))
    return cases


def case_by_id(case_id: str) -> Case | None:
    return next((c for c in load_cases() if c.case_id == case_id), None)
