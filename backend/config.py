"""Application configuration loaded from environment variables and .env files."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent

# Load root .env first, then backend/.env (without overriding already-set OS env vars)
load_dotenv(PROJECT_ROOT / ".env", override=False)
load_dotenv(BACKEND_DIR / ".env", override=False)


class Settings(BaseSettings):
    """Typed runtime settings for TWELFTHMAN."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    project_name: str = "TWELFTHMAN"
    default_user_id: str = "usr_901"

    # API Keys (NO OpenAI provider)
    google_api_key: str | None = Field(default=None, alias="GOOGLE_API_KEY")
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    nvidia_api_key: str | None = Field(default=None, alias="NVIDIA_API_KEY")

    # Ordered LLM model IDs (all swappable via .env with zero code changes)
    gemini_primary_model: str = Field(
        default="gemini-4-hydrogen", alias="GEMINI_PRIMARY_MODEL"
    )
    gemini_secondary_model: str = Field(
        default="gemini-3.5-flash-lite", alias="GEMINI_SECONDARY_MODEL"
    )
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_MODEL")
    groq_fast_model: str = Field(default="openai/gpt-oss-20b", alias="GROQ_FAST_MODEL")
    nvidia_model: str = Field(
        default="nvidia/nemotron-3.5-super-vl-120b-a12b", alias="NVIDIA_MODEL"
    )
    nvidia_fast_model: str = Field(
        default="nvidia/nemotron-3.5-lightning-30b-a3b", alias="NVIDIA_FAST_MODEL"
    )

    # Provider timeout & retry guardrails
    llm_timeout_seconds: float = Field(default=15.0, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=1, alias="LLM_MAX_RETRIES")

    # Eval judge (never Gemini: Gemini generates the answers being judged)
    eval_judge_providers: str = Field(
        default="groq,nvidia_nim", alias="EVAL_JUDGE_PROVIDERS"
    )
    eval_judge_model: str | None = Field(default=None, alias="EVAL_JUDGE_MODEL")

    # Local embeddings & CORS
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5", alias="EMBEDDING_MODEL"
    )
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173", alias="CORS_ORIGINS"
    )

    # Cost & latency (see docs/specs/cost-latency.md)
    semantic_cache_enabled: bool = Field(default=True, alias="SEMANTIC_CACHE_ENABLED")
    semantic_cache_threshold: float = Field(
        default=0.92, gt=0.0, le=1.0, alias="SEMANTIC_CACHE_THRESHOLD"
    )
    semantic_cache_max_entries: int = Field(
        default=256, ge=1, alias="SEMANTIC_CACHE_MAX_ENTRIES"
    )
    complexity_router_enabled: bool = Field(
        default=True, alias="COMPLEXITY_ROUTER_ENABLED"
    )
    metrics_window: int = Field(default=500, ge=1, alias="METRICS_WINDOW")

    # Agent depth (see docs/specs/agent-depth.md)
    llm_retry_attempts: int = Field(default=2, ge=1, alias="LLM_RETRY_ATTEMPTS")
    llm_backoff_base_seconds: float = Field(
        default=0.5, ge=0.0, alias="LLM_BACKOFF_BASE_SECONDS"
    )
    llm_backoff_max_seconds: float = Field(
        default=4.0, ge=0.0, alias="LLM_BACKOFF_MAX_SECONDS"
    )
    breaker_failure_threshold: int = Field(
        default=3, ge=1, alias="BREAKER_FAILURE_THRESHOLD"
    )
    breaker_cooldown_seconds: float = Field(
        default=30.0, ge=0.0, alias="BREAKER_COOLDOWN_SECONDS"
    )
    memory_max_turns: int = Field(default=6, ge=1, alias="MEMORY_MAX_TURNS")
    long_term_memory_enabled: bool = Field(
        default=False, alias="LONG_TERM_MEMORY_ENABLED"
    )

    # Compliance by design (see docs/specs/compliance.md)
    data_provider: Literal["synthetic"] = Field(default="synthetic", alias="DATA_PROVIDER")
    operator_adapter: Literal["mock"] = Field(default="mock", alias="OPERATOR_ADAPTER")
    approval_token_ttl_seconds: int = Field(
        default=300, ge=1, alias="APPROVAL_TOKEN_TTL_SECONDS"
    )

    @property
    def resolved_google_api_key(self) -> str | None:
        """Accept either GOOGLE_API_KEY or GEMINI_API_KEY seamlessly."""
        key = self.google_api_key or self.gemini_api_key
        return key.strip() if key and key.strip() else None

    @property
    def resolved_groq_api_key(self) -> str | None:
        key = self.groq_api_key
        return key.strip() if key and key.strip() else None

    @property
    def resolved_nvidia_api_key(self) -> str | None:
        key = self.nvidia_api_key
        return key.strip() if key and key.strip() else None

    @property
    def eval_judge_provider_list(self) -> list[str]:
        return [p.strip() for p in self.eval_judge_providers.split(",") if p.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def data_file_path(self) -> Path:
        return BACKEND_DIR / "mock_data.json"

    @property
    def pricing_file(self) -> Path:
        return BACKEND_DIR / "pricing.json"

    @property
    def compliance_config_file(self) -> Path:
        return BACKEND_DIR / "compliance.json"

    @property
    def policies_dir(self) -> Path:
        return BACKEND_DIR / "policies"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    # Ensure env files are loaded into process env only when missing
    for env_path in (PROJECT_ROOT / ".env", BACKEND_DIR / ".env"):
        if env_path.exists():
            load_dotenv(env_path, override=False)
    return Settings()


def reload_settings() -> Settings:
    """Clear settings cache (used in tests when monkeypatching env vars)."""
    get_settings.cache_clear()
    return get_settings()


def has_any_live_key() -> bool:
    s = get_settings()
    return bool(
        s.resolved_google_api_key
        or s.resolved_groq_api_key
        or s.resolved_nvidia_api_key
    )
