from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    project_name: str = "SAGE"
    host: str = "0.0.0.0"
    port: int = 5463
    db_url: str = "postgresql://postgres:postgres@127.0.0.1:5432/sage"

    # Upstream CHED CMO service (kurso). SAGE is a downstream consumer only.
    kurso_api_base_url: str = "https://kurso.kuyacarlo.dev"
    kurso_api_timeout_seconds: float = 20.0

    admin_key: str | None = None

    # Public write endpoint limits (per client IP)
    syllabus_rate_limit_per_minute: int = 5
    syllabus_rate_limit_per_hour: int = 20
    max_request_bytes: int = 262_144

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
