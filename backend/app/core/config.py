"""Centralised application configuration loaded from environment variables / .env.

Required variables fail fast with a readable message instead of a stack trace.
"""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- App ---
    app_name: str = "AI-Powered Adaptive Curriculum & Assignment Generator"
    environment: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- Database ---
    mongodb_uri: str = Field(..., description="MongoDB connection string")
    mongodb_db: str = "adaptive_learning"

    # --- Auth ---
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720

    # --- Groq LLM ---
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    # Free tier: each Groq model has its own daily token quota (~200k/day for gpt-oss-120b). When the primary
    # model's daily quota is used up, requests fall back to these models (comma-separated, tried in order).
    groq_fallback_models: str = "openai/gpt-oss-20b,qwen/qwen3.8-27b"
    groq_reasoning_effort: str | None = "low"  # reasoning models only; empty to disable
    groq_timeout_seconds: float = 120.0
    groq_max_retries: int = 6  # free tier: ride out per-minute token limits instead of failing
    groq_backoff_base_seconds: float = 1.0
    groq_backoff_max_seconds: float = 30.0

    # --- RAG ---
    max_upload_mb: int = 10  # keeps PDF parsing well inside a 512 MB instance
    chunk_size: int = 900
    chunk_overlap: int = 150
    retrieval_top_k: int = 5

    # --- Reinforcement learning ---
    rl_strategy: str = "linucb"  # linucb | epsilon_greedy
    rl_alpha: float = 1.0  # LinUCB exploration strength
    rl_epsilon: float = 0.15  # epsilon-greedy exploration rate
    reward_w_gain: float = 0.6
    reward_w_completion: float = 0.2
    reward_w_retention: float = 0.2
    retention_min_days: float = 3.0
    rl_failure_threshold: float = 0.3
    rl_repeat_penalty: float = 0.1
    rl_max_penalty: float = 0.3

    # --- Rate limiting: "<requests>/<seconds>" ---
    rate_limit_auth: str = "10/60"
    rate_limit_ai: str = "30/60"

    @field_validator("rl_strategy")
    @classmethod
    def _strategy(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in {"linucb", "epsilon_greedy"}:
            raise ValueError("RL_STRATEGY must be 'linucb' or 'epsilon_greedy'")
        return v

    @model_validator(mode="after")
    def _production_safety(self):
        if self.environment.lower() == "production" and self.jwt_secret.startswith("replace-with"):
            raise ValueError("JWT_SECRET is still the .env.example placeholder - set a real random secret in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Comma/space/semicolon-separated origins, each normalised to `scheme://host[:port]`.

        Browsers send the Origin header as exactly scheme://host[:port] (lowercase, no path, no trailing
        slash) and CORS matching is exact, so common copy-paste variants such as
        `https://app.vercel.app/`, `https://app.vercel.app/login`, quoted values or different
        capitalisation would otherwise silently block every request from the frontend."""
        out: list[str] = []
        for raw in re.split(r"[,\s;]+", self.cors_origins or ""):
            raw = raw.strip().strip("'\"").strip()
            if not raw:
                continue
            if raw == "*":
                out.append("*")
                continue
            parts = urlsplit(raw if "://" in raw else f"https://{raw}")
            if parts.scheme and parts.netloc:
                origin = f"{parts.scheme.lower()}://{parts.netloc.lower()}"
                if origin not in out:
                    out.append(origin)
        return out

    @property
    def groq_configured(self) -> bool:
        return bool(self.groq_api_key and self.groq_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        lines = ["", "Configuration error - check backend/.env (copy from backend/.env.example):"]
        for err in exc.errors():
            name = ".".join(str(p) for p in err["loc"]).upper()
            if err["type"] == "missing":
                lines.append(f"  - {name} is required but not set")
            else:
                lines.append(f"  - {name}: {err['msg']}")
        print("\n".join(lines), file=sys.stderr)
        raise SystemExit(1) from None
