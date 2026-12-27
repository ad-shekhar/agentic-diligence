import os
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.db.url import normalize_database_url


class Settings(BaseSettings):
    PROJECT_NAME: str = "Agentic Diligence"
    PROJECT_SLOGAN: str = "Verify what AI systems actually do—not what they're claimed to do."
    VERSION: str = "0.1.0"

    # Database (SQLite locally by default; PostgreSQL + psycopg3 in production)
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./agentic_diligence.db")
    AUTO_CREATE_TABLES: bool = True
    SEED_DEMO_ON_EMPTY: bool = False

    # Security, Public Demo & Multi-Tenancy RBAC
    # Local defaults keep dev/tests backward compatible; Render sets PUBLIC_DEMO_READONLY=true.
    AUTH_REQUIRED: bool = False
    PUBLIC_DEMO_READONLY: bool = False
    CORS_ALLOW_ORIGINS: str = "*"

    # Writable Artifact Directory (set AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts in read-only containers)
    AGD_DEFAULT_OUTPUT_DIR: str = "."

    # Ingestion Rate Limiting, Payload Caps & Async Worker Queue (Step 5)
    INGEST_RATE_LIMIT_REQUESTS: int = 300
    INGEST_RATE_LIMIT_WINDOW_SECONDS: int = 60
    INGEST_ASYNC_BYTE_THRESHOLD: int = 262144  # 256 KB
    INGEST_ASYNC_SPAN_THRESHOLD: int = 100
    MAX_UPLOAD_BYTES: int = 25 * 1024 * 1024  # 25 MB default (OTLP caps at 10 MB locally; override e.g. 2097152)

    # External Optional Demo Media URLs (keeps repo binary-free)
    DEMO_VIDEO_URL: Optional[str] = None
    DEMO_AUDIO_URL: Optional[str] = None

    # Model Pricing Defaults (v2026_09) - Cost per 1k tokens
    OPENAI_GPT4O_PROMPT_COST: float = 0.0025
    OPENAI_GPT4O_COMPLETION_COST: float = 0.0100
    OPENAI_GPT4O_MINI_PROMPT_COST: float = 0.00015
    OPENAI_GPT4O_MINI_COMPLETION_COST: float = 0.0006
    ANTHROPIC_CLAUDE_SONNET_PROMPT_COST: float = 0.0030
    ANTHROPIC_CLAUDE_SONNET_COMPLETION_COST: float = 0.0150
    LOCAL_LLAMA3_PROMPT_COST: float = 0.0002
    LOCAL_LLAMA3_COMPLETION_COST: float = 0.0004

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        return normalize_database_url(str(value or ""))

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()


def get_default_output_dir() -> str:
    """Returns configured writable artifact directory (respecting runtime env overrides)."""
    val = os.getenv("AGD_DEFAULT_OUTPUT_DIR")
    if val and val.strip():
        return val.strip()
    return settings.AGD_DEFAULT_OUTPUT_DIR or "."


def resolve_output_subdir(*parts: str) -> str:
    """Builds a subdirectory path under the configured artifact output root."""
    base = get_default_output_dir()
    if base == ".":
        return os.path.join(".", *parts)
    return os.path.join(base, *parts)


def get_cors_origins() -> List[str]:
    """Parses CORS_ALLOW_ORIGINS (`""` disables CORS middleware; `"*"` allows any origin)."""
    raw = (settings.CORS_ALLOW_ORIGINS or "").strip()
    if not raw:
        return []
    if raw == "*":
        return ["*"]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]
