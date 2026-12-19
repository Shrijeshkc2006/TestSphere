"""Application configuration via pydantic-settings."""
from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_BACKEND_ENV = _BACKEND_DIR / ".env"
_ROOT_ENV = _BACKEND_DIR.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(_ROOT_ENV), str(_BACKEND_ENV)],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    APP_ENV: str = "development"
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ALLOWED_ORIGINS: str = "http://localhost:5173,http://localhost:5174,http://localhost:3000"

    # Database — defaults to SQLite for zero-dependency local dev
    DATABASE_URL: str = "sqlite+aiosqlite:///./testsphere.db"
    DATABASE_URL_SYNC: str = "sqlite:///./testsphere.db"

    # Redis / Celery — optional for local dev
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"

    # AI provider selection ('groq' default primary, 'gemini' manually selectable)
    AI_PROVIDER: str = "groq"
    AI_DOM_GROUNDING_ENABLED: bool = True

    # Groq (OpenAI-compatible Chat Completions)
    GROQ_API_KEY: str = ""
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_TIMEOUT_SECONDS: int = Field(default=120, gt=0)

    # Gemini (loaded from .env / environment variables when AI_PROVIDER=gemini)
    GOOGLE_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GEMINI_TIMEOUT_SECONDS: int = Field(default=120, gt=0)

    # File upload
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE_MB: int = 100

    # Test execution
    PLAYWRIGHT_BROWSER: str = "chromium"
    TEST_TIMEOUT_SECONDS: int = 120
    PLAYWRIGHT_ACTION_TIMEOUT_MS: int = Field(default=5000, gt=0)
    PLAYWRIGHT_NAVIGATION_TIMEOUT_MS: int = Field(default=10000, gt=0)
    CONTAINER_MEMORY_LIMIT: str = "512m"
    CONTAINER_CPU_LIMIT: float = 1.0

    # Self-healing
    SELF_HEAL_ENABLED: bool = True
    SELF_HEAL_CONFIDENCE_THRESHOLD: float = 0.75

    # Artifacts
    SECURITY_ADVISORY_DB: str = ""
    ARTIFACT_DIR: str = "./artifacts"
    ARTIFACT_RETENTION_DAYS: int = 30

    # Demo mode
    DEMO_MODE: bool = False

    # JWT
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    ALGORITHM: str = "HS256"

    @property
    def IS_SQLITE(self) -> bool:
        return "sqlite" in self.DATABASE_URL

    @property
    def ALLOWED_ORIGINS_LIST(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def MAX_UPLOAD_SIZE_BYTES(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def ACTIVE_AI_PROVIDER(self) -> str:
        return (self.AI_PROVIDER or "groq").strip().lower()

    @property
    def AI_AVAILABLE(self) -> bool:
        provider = self.ACTIVE_AI_PROVIDER
        if provider == "groq":
            return bool((self.GROQ_API_KEY or "").strip())
        if provider == "gemini":
            return bool((self.GOOGLE_API_KEY or "").strip())
        return False

    @property
    def REDIS_AVAILABLE(self) -> bool:
        """Check if Redis is configured and reachable."""
        try:
            import redis
            r = redis.from_url(self.REDIS_URL, socket_connect_timeout=1)
            r.ping()
            return True
        except Exception:
            return False


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
