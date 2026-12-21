from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    llm_model: str = "openai:gpt-4o-mini"
    openai_api_key: str | None = None
    database_url: str | None = None
    vercel: str | None = None
    sensei_demo_llm: bool = False
    sensei_api_token: str | None = None

    @property
    def resolved_database_url(self) -> str:
        raw = (self.database_url or "").strip()
        if raw:
            return normalize_database_url(raw)
        if self.vercel:
            # Serverless filesystems are ephemeral; /tmp keeps the process alive
            # if DATABASE_URL is missing, but production still requires Postgres.
            return "sqlite:////tmp/sensei.db"
        return "sqlite:///./sensei.db"

    @property
    def database_kind(self) -> str:
        url = self.resolved_database_url
        if url.startswith("sqlite"):
            return "sqlite"
        return "postgresql"


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
