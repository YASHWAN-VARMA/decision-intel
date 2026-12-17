"""Runtime configuration. Secrets come from the environment only, never from code."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

load_dotenv(PROJECT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def read_env_file(path: Path) -> dict[str, str]:
    """The values a .env file holds, without touching os.environ."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def masked(value: str) -> str:
    """Enough to identify a key in a log, not enough to use it."""
    value = (value or "").strip()
    if not value:
        return "(empty)"
    if len(value) <= 12:
        return f"{value[:2]}...{value[-2:]} (length {len(value)})"
    return f"{value[:6]}...{value[-4:]} (length {len(value)})"


class Settings:
    # --- LLM (app reasoning) ---
    llm_provider: str = _env("LLM_PROVIDER", "groq")
    groq_api_key: str = _env("GROQ_API_KEY")
    llm_model: str = _env("LLM_MODEL", "openai/gpt-oss-20b")  # resolved at startup from the provider's model list
    gemini_api_key: str = _env("GEMINI_API_KEY")
    # Optional second provider: when the primary still returns 429 after its retries, the same stage
    # is retried once here. Leave LLM_FALLBACK_PROVIDER empty to keep the single-provider behaviour.
    llm_fallback_provider: str = _env("LLM_FALLBACK_PROVIDER", "groq")
    llm_fallback_model: str = _env("LLM_FALLBACK_MODEL")
    llm_base_url: str = _env("LLM_BASE_URL", "")
    llm_timeout_s: float = float(_env("LLM_TIMEOUT_S", "120"))
    # Minimum seconds between two provider calls across the whole process. The free tiers cap
    # requests per minute, so the pipeline paces itself instead of discovering the cap by failing.
    # 4.5s is about 13 calls a minute, just under Gemini's free 15 RPM.
    llm_min_interval_s: float = float(_env("LLM_MIN_INTERVAL_S", "10"))

    # --- Hindsight (persistent memory) ---
    hindsight_base_url: str = _env("HINDSIGHT_BASE_URL", "http://127.0.0.1:8888")
    # Hindsight Cloud (or any authenticated instance): sent as "Authorization: Bearer <key>".
    # Empty for a local server, which needs no auth.
    hindsight_api_key: str = _env("HINDSIGHT_API_KEY")
    # The key the memory service uses for its own LLM calls. Unset means it shares the app key,
    # which puts both processes in one per-minute budget; set it to a second key to split them.
    hindsight_llm_api_key: str = _env("HINDSIGHT_API_LLM_API_KEY")
    hindsight_bank_prefix: str = _env("HINDSIGHT_BANK_PREFIX", "decision-intel")
    hindsight_timeout_s: float = float(_env("HINDSIGHT_TIMEOUT_S", "120"))
    # "hindsight" (real server) or "dev" (clearly labelled local fallback, never claimed as Hindsight)
    memory_backend: str = _env("MEMORY_BACKEND", "hindsight")

    # --- app ---
    db_path: Path = Path(_env("DB_PATH", str(DATA_DIR / "decision_intel.db")))
    cors_origins: list[str] = [
        o.strip() for o in _env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
    ]
    case_file: Path = Path(_env("CASE_FILE", str(BACKEND_DIR / "app" / "dataset" / "cases.jsonl")))

    @property
    def provider_base_url(self) -> str:
        if self.llm_base_url:
            return self.llm_base_url
        if self.llm_provider == "gemini":
            return "https://generativelanguage.googleapis.com/v1beta/openai"
        return "https://api.groq.com/openai/v1"

    @property
    def llm_key(self) -> str:
        return self.gemini_api_key if self.llm_provider == "gemini" else self.groq_api_key

    def key_for(self, provider: str) -> str:
        return self.gemini_api_key if provider == "gemini" else self.groq_api_key

    @property
    def fallback_key(self) -> str:
        return self.key_for(self.llm_fallback_provider) if self.llm_fallback_provider else ""

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_key)


settings = Settings()
