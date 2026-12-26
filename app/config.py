import os
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    PROJECT_NAME: str = "Agentic Diligence"
    PROJECT_SLOGAN: str = "Verify what AI systems actually do—not what they're claimed to do."
    VERSION: str = "0.1.0"
    
    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./agentic_diligence.db")
    
    # Security & Multi-Tenancy RBAC (default False preserves local dev; set AUTH_REQUIRED=true in production)
    AUTH_REQUIRED: bool = False

    # Ingestion Rate Limiting & Async Worker Queue (Step 5)
    INGEST_RATE_LIMIT_REQUESTS: int = 300
    INGEST_RATE_LIMIT_WINDOW_SECONDS: int = 60
    INGEST_ASYNC_BYTE_THRESHOLD: int = 262144  # 256 KB
    INGEST_ASYNC_SPAN_THRESHOLD: int = 100
    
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
    
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
