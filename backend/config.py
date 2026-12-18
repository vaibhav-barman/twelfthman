"""Application configuration loaded from environment variables and .env files."""

from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Generated once per process; used only when JWT_SECRET is unset outside prod.
_EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(48)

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

    # App readiness (see docs/specs/app-readiness.md)
    app_env: Literal["dev", "test", "prod"] = Field(default="dev", alias="APP_ENV")
    jwt_secret: SecretStr | None = Field(default=None, alias="JWT_SECRET")
    jwt_algorithm: Literal["HS256"] = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_ttl_minutes: int = Field(default=60, ge=1, alias="JWT_TTL_MINUTES")
    webhook_secret: SecretStr | None = Field(default=None, alias="WEBHOOK_SECRET")
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_chat: str = Field(default="20/minute", alias="RATE_LIMIT_CHAT")
    rate_limit_login: str = Field(default="10/minute", alias="RATE_LIMIT_LOGIN")
    rate_limit_default: str = Field(default="120/minute", alias="RATE_LIMIT_DEFAULT")
    demo_admin_login_enabled: bool | None = Field(
        default=None, alias="DEMO_ADMIN_LOGIN_ENABLED"
    )
    # Daily demo budget for /chat and /chat/stream (protects the free AI quotas). 0 = off.
    demo_daily_chat_limit: int = Field(default=150, ge=0, alias="DEMO_DAILY_CHAT_LIMIT")
    demo_daily_chat_limit_per_ip: int = Field(
        default=25, ge=0, alias="DEMO_DAILY_CHAT_LIMIT_PER_IP"
    )
    # JSON file that keeps the counts across restarts (the demo restarts hourly). Empty =
    # in memory only.
    demo_usage_file: str | None = Field(default=None, alias="DEMO_USAGE_FILE")
    # Origin of the API when the SPA is served from elsewhere; added to the CSP connect-src.
    api_base_url: str | None = Field(default=None, alias="API_BASE_URL")

    # Production polish (see docs/specs/production.md)
    vector_store: Literal["memory", "qdrant"] = Field(default="memory", alias="VECTOR_STORE")
    qdrant_url: str | None = Field(default=None, alias="QDRANT_URL")
    qdrant_api_key: SecretStr | None = Field(default=None, alias="QDRANT_API_KEY")
    qdrant_collection_prefix: str = Field(
        default="twelfthman", alias="QDRANT_COLLECTION_PREFIX"
    )

    # Observability (LangSmith). Tracing runs only when LANGSMITH_TRACING is true AND a
    # key is set; see backend/observability.py.
    langsmith_tracing: bool = Field(default=False, alias="LANGSMITH_TRACING")
    langsmith_api_key: SecretStr | None = Field(default=None, alias="LANGSMITH_API_KEY")
    langsmith_project: str = Field(default="twelfthman-local", alias="LANGSMITH_PROJECT")
    langsmith_endpoint: str | None = Field(default=None, alias="LANGSMITH_ENDPOINT")
    langsmith_tracing_sampling_rate: float = Field(
        default=1.0, ge=0.0, le=1.0, alias="LANGSMITH_TRACING_SAMPLING_RATE"
    )

    @model_validator(mode="after")
    def _require_qdrant_url(self) -> Settings:
        if self.vector_store == "qdrant" and not (self.qdrant_url or "").strip():
            raise ValueError("QDRANT_URL must be set when VECTOR_STORE=qdrant")
        return self

    @model_validator(mode="after")
    def _reject_wildcard_cors_in_prod(self) -> Settings:
        if self.app_env == "prod" and "*" in self.cors_origin_list:
            raise ValueError("CORS_ORIGINS must not contain '*' when APP_ENV=prod")
        return self

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def demo_admin_login_allowed(self) -> bool:
        """Explicit setting wins; otherwise True in dev/test and False in prod."""
        if self.demo_admin_login_enabled is not None:
            return self.demo_admin_login_enabled
        return not self.is_prod

    def resolved_jwt_secret(self) -> str:
        """Return the signing secret. Prod requires JWT_SECRET; dev/test get an ephemeral one."""
        raw = self.jwt_secret.get_secret_value().strip() if self.jwt_secret else ""
        if raw:
            return raw
        if self.is_prod:
            raise RuntimeError("JWT_SECRET must be set when APP_ENV=prod")
        logger.warning(
            "JWT_SECRET is not set; using an ephemeral per-process secret "
            "(tokens become invalid on restart)"
        )
        return _EPHEMERAL_JWT_SECRET

    def effective_webhook_secret(self) -> str | None:
        """Webhook HMAC secret, or None when unset or blank."""
        raw = self.webhook_secret.get_secret_value().strip() if self.webhook_secret else ""
        return raw or None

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
