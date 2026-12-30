"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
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

    # Security & Authentication
    auth_mode: Literal["local", "hybrid", "clerk"] = "hybrid"
    secret_key: str = "dev-only-insecure-secret-key-replace-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    # Optional Clerk Authentication (RS256 JWKS verification)
    clerk_issuer: str = ""
    clerk_jwks_url: str = ""
    clerk_secret_key: str = ""
    clerk_authorized_parties: str = ""

    # Database (tuned for Supabase PostgreSQL + PgBouncer pooler)
    database_url: str = "postgresql+asyncpg://spendguard:spendguard_dev_pw@localhost:5432/spendguard"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle: int = 300
    db_pool_timeout: int = 30
    db_ssl_mode: str = ""  # "", "require", or "disable" (auto-detected from URL/host when empty)
    db_statement_cache_size: int | None = None  # Auto-set to 0 for Supabase PgBouncer (:6543)

    # Cookie settings (use COOKIE_SAMESITE=none for cross-origin Cloudflare Pages -> Render)
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_secure: bool | None = None

    # Optional Redis (Upstash TLS `rediss://` supported)
    redis_url: str = ""

    # Storage (local disk or Cloudflare R2 / S3-compatible)
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "./storage"
    storage_max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB
    storage_encryption_key: str = ""  # Optional Fernet key for client-side at-rest blob encryption
    s3_endpoint_url: str = ""  # R2: https://<ACCOUNT_ID>.r2.cloudflarestorage.com
    s3_bucket: str = ""
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_key_prefix: str = "receipts"
    s3_sse: str = ""  # Optional server-side encryption e.g. AES256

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

    # Tier 2 LLM Escalation (local Ollama or optional cloud OpenAI-compatible / Gemini)
    llm_provider: Literal["none", "ollama", "openai_compatible", "gemini"] = "none"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2

    # Ollama Local Inference Configuration
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_fallback_model: str = ""
    ollama_keep_alive: str = "5m"
    ollama_num_ctx: int = 4096
    ollama_timeout_seconds: float = 45.0

    # Email Import Allowlist (prevents SSRF via arbitrary IMAP hosts)
    imap_allowed_hosts: str = "imap.gmail.com,outlook.office365.com,imap.mail.yahoo.com"

    # Worker
    enable_embedded_worker: bool = False
    worker_poll_interval_seconds: float = 1.0
    worker_concurrency: int = 2
    worker_shutdown_grace_seconds: float = 15.0
    job_max_attempts: int = 4
    job_lease_seconds: int = 120

    # Observability
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    metrics_token: str = ""

    @model_validator(mode="after")
    def validate_security_invariants(self) -> Settings:
        if self.storage_encryption_key:
            from cryptography.fernet import Fernet

            try:
                Fernet(self.storage_encryption_key.encode("utf-8"))
            except Exception as exc:
                raise ValueError("STORAGE_ENCRYPTION_KEY must be a valid URL-safe base64 32-byte Fernet key.") from exc

        if self.environment in ("staging", "production"):
            if (
                len(self.secret_key) < 32
                or "change-me" in self.secret_key.lower()
                or "dev-only" in self.secret_key.lower()
            ):
                raise ValueError(
                    "SECRET_KEY must be at least 32 cryptographically random characters in staging/production."
                )
            if "spendguard_dev_pw" in self.database_url:
                raise ValueError(
                    "DATABASE_URL must not use the default development password in staging/production."
                )
            if "*" in self.cors_origin_list:
                raise ValueError(
                    "CORS_ORIGINS must not contain wildcard '*' when credentials are enabled in staging/production."
                )
            if self.storage_backend == "s3" and (
                not self.s3_bucket or not self.s3_access_key_id or not self.s3_secret_access_key
            ):
                raise ValueError(
                    "S3_BUCKET, S3_ACCESS_KEY_ID, and S3_SECRET_ACCESS_KEY are required when STORAGE_BACKEND=s3 in staging/production."
                )
            if self.cookie_samesite == "none" and self.cookie_secure is False:
                raise ValueError("COOKIE_SECURE cannot be false when COOKIE_SAMESITE=none.")
        if (
            self.environment == "production"
            and self.llm_provider == "ollama"
            and ("127.0.0.1" in self.ollama_base_url or "localhost" in self.ollama_base_url)
        ):
            raise ValueError(
                "LLM_PROVIDER=ollama pointing to localhost is for local development only. "
                "Set LLM_PROVIDER=none (or a cloud provider) in production."
            )
        if self.environment == "production" and self.debug:
            raise ValueError("DEBUG must be false in production.")
        return self

    def effective_cookie_secure(self, scheme: str = "http", forwarded_proto: str = "") -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        is_https = scheme == "https" or forwarded_proto.split(",")[0].strip().lower() == "https"
        return self.environment in ("staging", "production") or self.cookie_samesite == "none" or is_https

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

    @property
    def effective_clerk_jwks_url(self) -> str:
        if self.clerk_jwks_url.strip():
            return self.clerk_jwks_url.strip()
        if self.clerk_issuer.strip():
            return f"{self.clerk_issuer.strip().rstrip('/')}/.well-known/jwks.json"
        return ""

    @property
    def clerk_enabled(self) -> bool:
        return bool(self.effective_clerk_jwks_url)

    @property
    def clerk_azp_list(self) -> list[str]:
        return [p.strip() for p in self.clerk_authorized_parties.split(",") if p.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
