from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


INSECURE_SECRET_KEYS = {
    "",
    "dev-insecure-secret-key-change-in-production-64chars",
    "lifesync-super-secret-key-production-change-me",
    "CHANGE_ME_TO_A_SECURE_64_CHAR_RANDOM_HEX_STRING",
    "secret",
    "changeme",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "LifeSync AI"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    FRONTEND_URL: str = "http://localhost:5173"

    # Security & Authentication
    SECRET_KEY: str = "dev-insecure-secret-key-change-in-production-64chars"
    INTEGRATION_ENCRYPTION_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALLOWED_ORIGINS: List[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    ALLOW_DEV_MOCKS: bool = False
    RATE_LIMIT_AUTH_MAX_ATTEMPTS: int = 10
    RATE_LIMIT_AUTH_WINDOW_SECONDS: int = 60
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://lifesync:lifesync_secret@localhost:5432/lifesync_db"
    DATABASE_URL_SYNC: str = "postgresql+psycopg2://lifesync:lifesync_secret@localhost:5432/lifesync_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # AI Provider Settings
    DEFAULT_AI_PROVIDER: str = "openai_compatible"
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    DEFAULT_CHAT_MODEL: str = "gpt-4o-mini"
    DEFAULT_REASONING_MODEL: str = "gpt-4o"
    DEFAULT_EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIMENSIONS: int = 1536
    MAX_TOOL_CALLS_PER_TURN: int = 6
    COMPUTER_USE_LOCAL_AGENT_ENABLED: bool = False

    # Local Model Settings (Ollama / vLLM / Custom)
    LOCAL_LLM_BASE_URL: str = "http://localhost:11434/v1"
    LOCAL_CHAT_MODEL: str = "llama3.1:8b"
    LOCAL_EMBEDDING_MODEL: str = "nomic-embed-text"

    # External Integrations (Google OAuth & Gmail)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:5173/integrations/callback"

    # External Integrations (Microsoft Outlook & Graph)
    MICROSOFT_CLIENT_ID: str = ""
    MICROSOFT_CLIENT_SECRET: str = ""
    MICROSOFT_REDIRECT_URI: str = "http://localhost:5173/integrations/callback"

    # External Integrations (GitHub)
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    GITHUB_REDIRECT_URI: str = "http://localhost:5173/integrations/callback"

    # External Integrations (Notion)
    NOTION_CLIENT_ID: str = ""
    NOTION_CLIENT_SECRET: str = ""
    NOTION_REDIRECT_URI: str = "http://localhost:5173/integrations/callback"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() in {"production", "prod"}

    @property
    def cors_origins_list(self) -> List[str]:
        if isinstance(self.ALLOWED_ORIGINS, str):
            return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]
        return list(self.ALLOWED_ORIGINS)

    def validate_production_security(self) -> None:
        """Fail fast if production configuration contains insecure defaults."""
        if not self.is_production:
            return
        errors: List[str] = []
        if self.SECRET_KEY in INSECURE_SECRET_KEYS or len(self.SECRET_KEY) < 32:
            errors.append("SECRET_KEY must be set to a strong >=32-char non-default value in production.")
        if not self.INTEGRATION_ENCRYPTION_KEY or len(self.INTEGRATION_ENCRYPTION_KEY.strip()) < 16:
            errors.append("INTEGRATION_ENCRYPTION_KEY must be set to a strong >=16-char value in production.")
        if "lifesync_secret" in (self.DATABASE_URL or ""):
            errors.append("DATABASE_URL must not use default development password 'lifesync_secret' in production.")
        if self.DEBUG:
            errors.append("DEBUG must be false in production.")
        if self.ALLOW_DEV_MOCKS:
            errors.append("ALLOW_DEV_MOCKS must be false in production.")
        if any("*" in o for o in self.cors_origins_list):
            errors.append("Wildcard CORS origins are forbidden in production.")
        if errors:
            raise RuntimeError("Production security configuration check failed: " + " | ".join(errors))


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
