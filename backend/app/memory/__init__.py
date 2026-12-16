"""Memory backend selection, with an honest degraded state."""
from __future__ import annotations

import threading

from ..config import settings
from .base import MemoryBackend, MemoryUnavailable
from .dev_backend import DevBackend
import asyncio
from concurrent.futures import ThreadPoolExecutor

_lock = threading.Lock()
_backend: MemoryBackend | None = None
_state: dict = {"backend": "unset", "reachable": False, "note": ""}


def get_memory() -> tuple[MemoryBackend, dict]:
    global _backend, _state
    with _lock:
        if _backend is None:
            _backend, _state = _select()
        return _backend, dict(_state)


def _select() -> tuple[MemoryBackend, dict]:
    if settings.memory_backend == "hindsight":
        try:
            from .hindsight_backend import HindsightBackend

            backend = HindsightBackend()
            health = backend.health()
            if health.get("reachable"):
                return backend, {"backend": "hindsight", "reachable": True,
                                 "note": f"Hindsight {health.get('version', '')} at {settings.hindsight_base_url}".strip()}
            note = f"Hindsight not reachable at {settings.hindsight_base_url}: {health.get('error', 'unknown error')}"
        except Exception as exc:
            note = f"Hindsight client unavailable: {exc}"
        dev = DevBackend(settings.db_path)
        return dev, {"backend": "dev", "reachable": True, "note": note + " Running the labelled development adapter."}
    dev = DevBackend(settings.db_path)
    return dev, {"backend": "dev", "reachable": True, "note": "MEMORY_BACKEND=dev: labelled development adapter, not Hindsight."}


def reset_memory() -> None:
    global _backend, _state
    with _lock:
        _backend = None
