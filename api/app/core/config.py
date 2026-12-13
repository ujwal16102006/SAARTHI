from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LiveKit
    LIVEKIT_URL: str = ""
    LIVEKIT_API_KEY: str = ""
    LIVEKIT_API_SECRET: str = ""

    # Voice Provider Routing (sarvam | smallestai)
    VOICE_PROVIDER: str = "sarvam"
    STT_PROVIDER: str = ""
    TTS_PROVIDER: str = ""

    # Sarvam
    SARVAM_API_KEY: str = ""
    STT_MODEL: str = "saaras:v4"
    TTS_MODEL: str = "bulbul:v4-flash"

    # Smallest AI (Waves: Lightning TTS & Pulse STT)
    SMALLEST_API_KEY: str = ""
    SMALLEST_BASE_URL: str = "https://api.smallest.ai/waves/v1"
    SMALLEST_WS_URL: str = "wss://api.smallest.ai/waves/v1/tts/live"
    SMALLEST_TTS_MODEL: str = "lightning_v3.1_pro"
    SMALLEST_STT_MODEL: str = "pulse"
    SMALLEST_VOICE_ID: str = ""

    # OpenAI-compatible LLM & Embeddings (supports OPENAI_* and LLM_*)
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-6-luna"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    EMBEDDING_PROVIDER: str = "auto"  # auto | openai | local
    EMBEDDING_MODEL: str = "text-embedding-3-small"  # text-embedding-3-small | text-embedding-ada-002
    EMBEDDING_DIMENSIONS: int = 1536

    # Database & Redis
    DATABASE_URL: str = "postgresql+asyncpg://saarthi:saarthi_dev_pass@127.0.0.1:5433/saarthi"
    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    # Twilio & Telephony
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_WHATSAPP_FROM: str = ""
    TWILIO_CONTENT_SID: str = ""
    SIP_TRUNK_ID: str = ""
    NURSE_PHONE: str = ""

    # Auth & App
    CONSOLE_USER: str = "supervisor"
    CONSOLE_PASSWORD: str = "change-me-local-dev-only"
    RECEPTIONIST_USER: str = "receptionist"
    RECEPTIONIST_PASSWORD: str = "receptionist-demo-local"
    NURSE_USER: str = "nurse"
    NURSE_PASSWORD: str = "nurse-demo-local"
    SESSION_SECRET: str = "local-dev-session-secret-change-in-prod"
    INTERNAL_SERVICE_KEY: str = ""
    HOSPITAL_TIMEZONE: str = "Asia/Kolkata"
    APP_ENV: str = "development"
    ALLOW_DEMO_LOGIN: bool = True

    @property
    def is_demo_login_enabled(self) -> bool:
        """Allow quick-fill demo credentials ONLY in non-production local/demo environments."""
        return bool(
            self.ALLOW_DEMO_LOGIN
            and self.APP_ENV.strip().lower() in {"development", "local", "demo", "test"}
        )

    @property
    def effective_llm_api_key(self) -> str:
        return self.LLM_API_KEY.strip() or self.OPENAI_API_KEY.strip()

    @property
    def effective_llm_base_url(self) -> str:
        return (self.LLM_BASE_URL.strip() or self.OPENAI_BASE_URL.strip() or "https://api.openai.com/v1").rstrip("/")

    @property
    def effective_llm_model(self) -> str:
        return self.LLM_MODEL.strip() or self.OPENAI_MODEL.strip() or "gpt-6-luna"

    @property
    def effective_embedding_api_key(self) -> str:
        return self.OPENAI_API_KEY.strip() or self.LLM_API_KEY.strip()

    @property
    def effective_embedding_base_url(self) -> str:
        return (self.OPENAI_BASE_URL.strip() or self.LLM_BASE_URL.strip() or "https://api.openai.com/v1").rstrip("/")

    @property
    def sync_database_url(self) -> str:
        """Return psycopg-compatible sync URL for Alembic."""
        return self.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql+psycopg://")

    @property
    def twilio_whatsapp_configured(self) -> bool:
        return bool(
            self.TWILIO_ACCOUNT_SID.strip()
            and self.TWILIO_AUTH_TOKEN.strip()
            and self.TWILIO_WHATSAPP_FROM.strip()
        )

    @property
    def effective_service_key(self) -> str:
        import hashlib

        explicit = self.INTERNAL_SERVICE_KEY.strip()
        if explicit:
            return explicit
        return hashlib.sha256(f"saarthi-internal:{self.SESSION_SECRET}".encode("utf-8")).hexdigest()[:40]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
