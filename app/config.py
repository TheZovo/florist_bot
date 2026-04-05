from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    DATABASE_URL: str = "postgresql+asyncpg://florist:florist@db:5432/florist"
    APP_TIMEZONE: str = "Europe/Minsk"

    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_FLORIST_BOT_TOKEN: str = ""
    TELEGRAM_BARISTA_BOT_TOKEN: str = ""
    PUBLIC_BASE_URL: str = "http://localhost:8000"
    TELEGRAM_MINIAPP_URL: str = ""
    CUSTOMER_BOT_ENABLED: bool = True
    FLORIST_BOT_ENABLED: bool = True
    BARISTA_BOT_ENABLED: bool = True
    TELEGRAM_POLL_RETRY_SECONDS: int = 20

    FLORIST_CHAT_ID: int | None = None
    BARISTA_CHAT_ID: int | None = None
    FLORIST_SECRET: str = ""
    BARISTA_SECRET: str = "bloom-flow-florist-secret"

    INITDATA_TTL_SECONDS: int = 86400
    SESSION_TTL_SECONDS: int = 2592000
    SESSION_SECRET: str = "change-me-bloom-flow-session-secret"
    DEBUG_ALLOW_FAKE_INITDATA: bool = False
    DEFAULT_PICKUP_ETA_MINUTES: int = 25
    AUTO_SEED: bool = True

    @property
    def MINIAPP_URL(self) -> str:
        if self.TELEGRAM_MINIAPP_URL.strip():
            return self.TELEGRAM_MINIAPP_URL.strip()
        return f"{self.PUBLIC_BASE_URL.rstrip('/')}/miniapp"

    @property
    def STAFF_BOT_TOKEN(self) -> str:
        return self.TELEGRAM_FLORIST_BOT_TOKEN.strip() or self.TELEGRAM_BARISTA_BOT_TOKEN.strip()

    @property
    def STAFF_BOT_ENABLED(self) -> bool:
        if self.TELEGRAM_FLORIST_BOT_TOKEN.strip():
            return self.FLORIST_BOT_ENABLED
        return self.BARISTA_BOT_ENABLED

    @property
    def STAFF_CHAT_ID(self) -> int | None:
        if self.FLORIST_CHAT_ID is not None:
            return self.FLORIST_CHAT_ID
        return self.BARISTA_CHAT_ID

    @property
    def STAFF_SECRET(self) -> str:
        return self.FLORIST_SECRET.strip() or self.BARISTA_SECRET.strip() or "bloom-flow-florist-secret"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
