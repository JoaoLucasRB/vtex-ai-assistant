from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = (
        "postgresql+psycopg://catalog_app:local_app_password@localhost:5432/catalog_ai"
    )
    bridge_secret: str = ""
    credential_key: str = ""
    public_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:5173"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = ""
    vtex_credentials_json: str = "{}"
    write_enabled: bool = False
    allow_fixture_catalog: bool = False
    monthly_token_limit: int = 1000000
    max_products: int = 100
    langsmith_tracing: bool = False


@lru_cache
def settings() -> Settings:
    return Settings()
