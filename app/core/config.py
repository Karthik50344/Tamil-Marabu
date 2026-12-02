"""Application settings (Pydantic Settings). All deployment-specific values come from the environment."""
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PLACEHOLDER_SECRETS = {
    "", "changeme", "secret", "replace-with-a-secure-random-secret",
    "replace-with-a-secure-random-secret-of-at-least-32-chars",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Tamil Marabu API"
    app_version: str = "1.0.0"
    app_env: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+asyncpg://user:password@localhost:5432/tamil_marabu"
    test_database_url: str | None = None
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_statement_timeout_ms: int = 15000

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30
    password_reset_expire_minutes: int = 30
    email_verification_expire_hours: int = 48

    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://localhost:3001"]
    redis_url: str | None = None

    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"

    storage_provider: Literal["local", "s3"] = "local"
    storage_local_path: str = "./storage_data"
    storage_bucket: str = ""
    storage_access_key: str = ""
    storage_secret_key: str = ""
    storage_endpoint: str = ""

    default_timezone: str = "Asia/Kolkata"
    max_request_bytes: int = 5 * 1024 * 1024
    trust_proxy_headers: bool = False

    login_max_failed_attempts: int = 5
    login_lockout_minutes: int = 15
    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 10
    require_email_verification: bool = False
    registration_enabled: bool = True

    enforce_four_eyes: bool = True
    require_provenance_for_publish: bool = True

    search_fold_tamil_digits: bool = True
    search_min_similarity: float = 0.45

    email_backend: Literal["console", "smtp", "outbox"] = "console"
    email_from: str = "no-reply@tamilmarabu.example"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    public_web_url: str = "http://localhost:3000"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("redis_url", "test_database_url", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        return v or None

    @model_validator(mode="after")
    def _validate_environment(self) -> "Settings":
        if self.app_env in ("staging", "production"):
            problems = []
            if self.debug:
                problems.append("DEBUG must be false")
            if self.jwt_secret_key in PLACEHOLDER_SECRETS or len(self.jwt_secret_key) < 32:
                problems.append("JWT_SECRET_KEY must be a real secret of at least 32 characters")
            if "user:password@" in self.database_url:
                problems.append("DATABASE_URL still contains placeholder credentials")
            if "*" in self.cors_origins:
                problems.append("CORS_ORIGINS must be an explicit allowlist")
            if self.log_format != "json":
                problems.append("LOG_FORMAT should be json")
            if problems:
                raise ValueError("Unsafe settings for " + self.app_env + ": " + "; ".join(problems))
        elif len(self.jwt_secret_key) < 16:
            raise ValueError("JWT_SECRET_KEY must be set (min 16 chars) — see .env.example")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
