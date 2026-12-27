"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SpendGuard AI"
    environment: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"

    # Security
    secret_key: str = "dev-only-insecure-secret-key-replace-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    # Database
    database_url: str = "postgresql+asyncpg://spendguard:spendguard_dev_pw@localhost:5432/spendguard"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Optional Redis
    redis_url: str = ""

    # Storage
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "./storage"
    storage_max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB
    storage_encryption_key: str = ""  # Optional Fernet key for at-rest blob encryption

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"

    # Rate Limiting
    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 20

    # AI & OCR
    ocr_enabled: bool = True
    ocr_language: str = "eng"
    ocr_max_dimension: int = 2200
    ocr_pdf_max_pages: int = 20
    ai_escalation_confidence_threshold: float = 0.72

    # Optional Cloud LLM Escalation (Tier 2)
    llm_provider: Literal["none", "openai_compatible", "gemini"] = "none"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2

    # Email Import Allowlist (prevents SSRF via arbitrary IMAP hosts)
    imap_allowed_hosts: str = "imap.gmail.com,outlook.office365.com,imap.mail.yahoo.com"

    # Worker
    enable_embedded_worker: bool = False
    worker_poll_interval_seconds: float = 1.0
    worker_concurrency: int = 2
    worker_shutdown_grace_seconds: float = 15.0
    job_max_attempts: int = 4
    job_lease_seconds: int = 120

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str, info) -> str:
        env = info.data.get("environment", "development")
        if env == "production" and (
            len(v) < 32 or "change-me" in v.lower() or "dev-only" in v.lower()
        ):
            raise ValueError("SECRET_KEY must be at least 32 cryptographically random characters in production.")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def imap_allowed_host_set(self) -> set[str]:
        return {h.strip().lower() for h in self.imap_allowed_hosts.split(",") if h.strip()}

    @property
    def storage_root(self) -> Path:
        return Path(self.storage_local_path).resolve()

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
