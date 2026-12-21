from functools import lru_cache
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    llm_model: str = "openai:gpt-4o-mini"
    openai_api_key: str | None = None
    database_url: str | None = None
    vercel: str | None = None
    sensei_demo_llm: bool = False
    sensei_api_token: str | None = None
    neon_auth_base_url: str | None = None
    neon_auth_jwks_url: str | None = None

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

    @property
    def auth_enabled(self) -> bool:
        return bool(self.resolved_jwks_url)

    @property
    def resolved_jwks_url(self) -> str:
        explicit = (self.neon_auth_jwks_url or "").strip()
        if explicit:
            return explicit
        base = (self.neon_auth_base_url or "").strip().rstrip("/")
        if base:
            return f"{base}/.well-known/jwks.json"
        return ""

    @property
    def neon_auth_origin(self) -> str:
        source = (self.neon_auth_base_url or self.neon_auth_jwks_url or "").strip()
        if not source:
            return ""
        parsed = urlparse(source)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
