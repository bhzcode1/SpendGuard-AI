"""Tests for Supabase PostgreSQL URL/SSL/PgBouncer tuning, Upstash Redis rate limiter, cookies, and cloud security invariants."""

from __future__ import annotations

import ssl
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.database import build_pg_connect_args, normalize_database_url
from app.middleware import InMemoryRateLimiter, RedisRateLimiter


def test_supabase_url_normalization_and_pooler_args():
    raw = "postgres://postgres.abc:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require&pgbouncer=true"
    clean, extracted = normalize_database_url(raw)
    assert clean == "postgresql+asyncpg://postgres.abc:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    assert extracted["sslmode"] == "require"
    assert extracted["pgbouncer"] == "true"

    cfg = Settings(environment="production", secret_key="x" * 40, database_url=raw, storage_backend="local")
    args = build_pg_connect_args(raw, extracted, cfg)
    assert args["statement_cache_size"] == 0
    assert isinstance(args["ssl"], ssl.SSLContext)
    assert args["command_timeout"] == 60


def test_direct_supabase_ssl_auto_detected_without_query_param():
    raw = "postgresql://postgres:secret@db.xyzcompany.supabase.co:5432/postgres"
    clean, extracted = normalize_database_url(raw)
    assert clean.startswith("postgresql+asyncpg://")
    cfg = Settings(environment="production", secret_key="x" * 40, database_url=raw, storage_backend="local")
    args = build_pg_connect_args(raw, extracted, cfg)
    assert isinstance(args["ssl"], ssl.SSLContext)
    assert "statement_cache_size" not in args


def test_production_config_invariants_reject_insecure_cloud_defaults():
    # Missing R2 credentials in production fails fast
    with pytest.raises(ValueError, match="S3_BUCKET"):
        Settings(
            environment="production",
            secret_key="x" * 40,
            database_url="postgresql+asyncpg://u:p@db.example.com/db",
            storage_backend="s3",
        )

    # Loopback Ollama rejected in production (local development only)
    with pytest.raises(ValueError, match="local development only"):
        Settings(
            environment="production",
            secret_key="x" * 40,
            database_url="postgresql+asyncpg://u:p@db.example.com/db",
            llm_provider="ollama",
            ollama_base_url="http://127.0.0.1:11434",
        )

    # COOKIE_SAMESITE=none cannot disable Secure
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(
            environment="production",
            secret_key="x" * 40,
            database_url="postgresql+asyncpg://u:p@db.example.com/db",
            cookie_samesite="none",
            cookie_secure=False,
        )

    # Valid cross-origin Cloudflare Pages -> Render cookie config passes
    valid = Settings(
        environment="production",
        secret_key="x" * 40,
        database_url="postgresql+asyncpg://u:p@db.example.com/db",
        cookie_samesite="none",
        storage_backend="s3",
        s3_bucket="spendguard-prod",
        s3_access_key_id="ak",
        s3_secret_access_key="sk",
    )
    assert valid.effective_cookie_secure(scheme="http", forwarded_proto="https") is True


@pytest.mark.asyncio
async def test_redis_rate_limiter_allows_blocks_and_falls_back():
    fallback = InMemoryRateLimiter()

    class _FakePipe:
        def __init__(self, store: dict[str, int]):
            self.store = store
            self.key = ""

        def incr(self, key: str):
            self.key = key
            self.store[key] = self.store.get(key, 0) + 1

        def expire(self, _key: str, _ttl: int):
            return None

        async def execute(self):
            return [self.store[self.key], True]

    class _FakeRedis:
        def __init__(self):
            self.store: dict[str, int] = {}

        def pipeline(self):
            return _FakePipe(self.store)

        async def ping(self):
            return True

    fake_redis = _FakeRedis()
    limiter = RedisRateLimiter("rediss://fake.upstash.io:6379", fallback, client=fake_redis)
    assert await limiter.ping() is True
    assert (await limiter.allow("api:1.2.3.4", limit=2))[0] is True
    assert (await limiter.allow("api:1.2.3.4", limit=2))[0] is True
    allowed, retry_after = await limiter.allow("api:1.2.3.4", limit=2)
    assert allowed is False and retry_after >= 1

    # Simulate Redis outage -> falls back gracefully to InMemoryRateLimiter instead of crashing
    broken_client = AsyncMock()
    broken_client.pipeline = lambda: (_ for _ in ()).throw(ConnectionError("redis down"))
    broken_client.ping = AsyncMock(side_effect=ConnectionError("redis down"))
    degraded = RedisRateLimiter("rediss://broken.upstash.io:6379", fallback, client=broken_client)
    assert await degraded.ping() is False
    ok, _ = await degraded.allow("api:9.9.9.9", limit=1)
    assert ok is True
    ok2, _ = await degraded.allow("api:9.9.9.9", limit=1)
    assert ok2 is False
