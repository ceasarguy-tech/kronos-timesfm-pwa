"""Application settings loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(minimum, int(raw.strip()))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    app_api_key: str
    gemini_api_key: str
    gemini_model: str
    hf_token: str
    kronos_model: str
    kronos_tokenizer: str
    timesfm_model: str
    kronos_lookback: int
    kronos_samples: int
    timesfm_lookback: int
    timesfm_symmetric: bool
    preload_models: bool
    cache_db_path: Path
    cache_ttl_seconds: int
    rate_limit_per_minute: int
    mock_models: bool
    cors_origins: tuple[str, ...]

    @classmethod
    def from_env(cls) -> "Settings":
        base_dir = Path(os.environ.get("APP_DATA_DIR", "/tmp/kronos_timesfm_data"))
        cors_raw = os.environ.get("CORS_ORIGINS", "*").strip()
        cors_origins = tuple(x.strip() for x in cors_raw.split(",") if x.strip()) or ("*",)
        return cls(
            app_api_key=os.environ.get("APP_API_KEY", "").strip(),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_model=os.environ.get("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium",
            hf_token=(
                os.environ.get("HF_TOKEN", "").strip()
                or os.environ.get("HUGGING_FACE_HUB_TOKEN", "").strip()
            ),
            kronos_model=os.environ.get("KRONOS_MODEL", "NeoQuasar/Kronos-small").strip(),
            kronos_tokenizer=os.environ.get(
                "KRONOS_TOKENIZER", "NeoQuasar/Kronos-Tokenizer-base"
            ).strip(),
            timesfm_model=os.environ.get("TIMESFM_MODEL", "google/timesfm-3.0-pytorch").strip(),
            kronos_lookback=_env_int("KRONOS_LOOKBACK", 200, minimum=60),
            kronos_samples=_env_int("KRONOS_SAMPLES", 5, minimum=1),
            timesfm_lookback=_env_int("TIMESFM_LOOKBACK", 256, minimum=64),
            timesfm_symmetric=_env_bool("TIMESFM_SYMMETRIC", True),
            preload_models=_env_bool("PRELOAD_MODELS", False),
            cache_db_path=base_dir / "forecast_cache.sqlite3",
            cache_ttl_seconds=_env_int("CACHE_TTL_SECONDS", 21600, minimum=60),
            rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", 20, minimum=1),
            mock_models=_env_bool("MOCK_MODELS", False),
            cors_origins=cors_origins,
        )
