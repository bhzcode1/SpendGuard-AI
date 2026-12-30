"""Async SQLAlchemy 2.0 database engine and session factory.

Optimized for Supabase PostgreSQL (direct or PgBouncer transaction pooler) and local dev:
- Normalizes `postgres://` and `postgresql://` dashboard URLs to `postgresql+asyncpg://`.
- Strips `sslmode` / `pgbouncer` query params that asyncpg rejects as kwargs and converts
  them to asyncpg `connect_args` (`ssl="require"`, `statement_cache_size=0`).
- Sets `pool_pre_ping=True`, `pool_recycle`, and `pool_timeout` for resilient cloud pools.
"""

from __future__ import annotations

import ssl
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings


class Base(DeclarativeBase):
    pass


def normalize_database_url(raw_url: str) -> tuple[str, dict[str, str]]:
    """Convert Postgres URLs to asyncpg dialect and extract cloud-specific query flags."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and not url.startswith("postgresql+"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    if not url.startswith("postgresql+asyncpg://"):
        return url, {}

    parts = urlsplit(url)
    extracted: dict[str, str] = {}
    kept_pairs: list[tuple[str, str]] = []
    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        lk = key.lower()
        if lk in ("sslmode", "pgbouncer", "statement_cache_size", "channel_binding"):
            extracted[lk] = val.lower()
        else:
            kept_pairs.append((key, val))

    clean_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept_pairs), parts.fragment))
    return clean_url, extracted


def build_pg_connect_args(
    raw_url: str,
    extracted_params: dict[str, str],
    settings: Settings,
) -> dict[str, Any]:
    """Build asyncpg connect_args for SSL and PgBouncer/Supabase pooler compatibility."""
    args: dict[str, Any] = {"command_timeout": 60}
    parts = urlsplit(raw_url)
    host = (parts.hostname or "").lower()
    port = parts.port

    # SSL mode resolution
    ssl_mode = (settings.db_ssl_mode or extracted_params.get("sslmode") or "").lower()
    if not ssl_mode and any(suffix in host for suffix in (".supabase.co", ".supabase.com", ".render.com", ".neon.tech")):
        ssl_mode = "require"

    if ssl_mode in ("require", "verify-ca", "verify-full"):
        if ssl_mode == "require":
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            args["ssl"] = ctx
        else:
            args["ssl"] = ssl.create_default_context()
    elif ssl_mode == "disable":
        args["ssl"] = False

    # Supabase Transaction Pooler (port 6543 / pooler host / pgbouncer=true) requires disabled prepared statements
    stmt_cache = settings.db_statement_cache_size
    if stmt_cache is None and "statement_cache_size" in extracted_params:
        try:
            stmt_cache = int(extracted_params["statement_cache_size"])
        except ValueError:
            stmt_cache = None
    if stmt_cache is None and (
        extracted_params.get("pgbouncer") in ("true", "1", "yes")
        or port == 6543
        or "pooler.supabase.com" in host
    ):
        stmt_cache = 0

    if stmt_cache is not None:
        args["statement_cache_size"] = stmt_cache

    return args


def _build_engine(database_url: str | None = None) -> AsyncEngine:
    settings = get_settings()
    raw_url = database_url or settings.database_url
    clean_url, extracted = normalize_database_url(raw_url)
    kwargs: dict[str, Any] = {"echo": settings.debug, "pool_pre_ping": True}

    if clean_url.startswith("postgresql"):
        kwargs["connect_args"] = build_pg_connect_args(raw_url, extracted, settings)
        if settings.environment == "testing":
            kwargs["poolclass"] = NullPool
        else:
            kwargs["pool_size"] = settings.db_pool_size
            kwargs["max_overflow"] = settings.db_max_overflow
            kwargs["pool_recycle"] = settings.db_pool_recycle
            kwargs["pool_timeout"] = settings.db_pool_timeout
    else:
        kwargs["connect_args"] = {"check_same_thread": False}

    eng = create_async_engine(clean_url, **kwargs)

    if clean_url.startswith("sqlite"):
        @event.listens_for(eng.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return eng


engine: AsyncEngine = _build_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
