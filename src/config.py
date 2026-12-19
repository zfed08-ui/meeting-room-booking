from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+asyncpg://booking:booking@localhost:5432/booking"
    secret_key: str = "development-only-change-me"
    calendar_base_url: str = "http://localhost:9000"
    calendar_connect_timeout: float = 2.0
    calendar_read_timeout: float = 3.0


settings = Settings()
