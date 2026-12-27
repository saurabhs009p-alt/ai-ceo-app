"""Environment-driven application configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_path: str = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "ai_ceo.db"))
    seed_csv_path: str = os.getenv("SEED_CSV_PATH", str(BASE_DIR / "products.csv"))
    default_currency: str = os.getenv("DEFAULT_CURRENCY", "INR").upper()
    owner_spending_limit: float = float(os.getenv("OWNER_SPENDING_LIMIT", "10000"))
    min_margin_pct: float = float(os.getenv("MIN_MARGIN_PCT", "10"))
    auto_scan_enabled: bool = _parse_bool(os.getenv("AUTO_SCAN_ENABLED"), default=False)
    auto_scan_interval_minutes: int = max(5, int(os.getenv("AUTO_SCAN_INTERVAL_MINUTES", "60")))
    enable_pytrends: bool = _parse_bool(os.getenv("ENABLE_PYTRENDS"), default=False)
    llm_provider: str = os.getenv("LLM_PROVIDER", "deterministic").lower()
    llm_model: str = os.getenv("LLM_MODEL", "")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")


settings = Settings()
