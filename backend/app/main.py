"""SpendGuard AI — FastAPI Application Entrypoint."""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text

from app.config import get_settings
from app.database import AsyncSessionLocal, Base, engine
from app.jobs import worker_loop
from app.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.models import Job
from app.observability import configure_logging, metrics
from app.routers import auth, intelligence, notifications, products, receipts, sync

logger = logging.getLogger("spendguard")


async def _get_job_queue_depth() -> dict[str, int]:
    """Aggregate job counts by status (no tenant/user PII)."""
    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status))
        counts = {"pending": 0, "running": 0, "dead": 0}
        for status, count in res.all():
            if status in counts:
                counts[status] = int(count)
        return counts


def _verify_metrics_access(
    request: Request,
    authorization: str | None = Header(default=None),
    x_metrics_token: str | None = Header(default=None),
) -> None:
    settings = get_settings()
    expected = settings.metrics_token
    if expected:
        candidate = x_metrics_token or ""
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate or not hmac.compare_digest(candidate, expected):
            raise HTTPException(status_code=401, detail="Invalid or missing metrics token.")
        return
    # Without METRICS_TOKEN, only allow scraping in development/testing (fail closed in staging/prod)
    if settings.environment in ("staging", "production"):
        raise HTTPException(
            status_code=403,
            detail="Metrics endpoint disabled in staging/production without METRICS_TOKEN.",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Ensure local storage directory exists only when using local disk backend
    if settings.storage_backend == "local":
        settings.storage_root.mkdir(parents=True, exist_ok=True)
    # In local SQLite/dev mode ensure tables exist; production uses Alembic migrations
    if settings.environment in ("development", "testing"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    stop_event = asyncio.Event()
    worker_task = None
    if settings.environment != "testing" and settings.enable_embedded_worker:
        logger.info("Embedded background worker enabled inside API process.")
        worker_task = asyncio.create_task(worker_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if worker_task:
            try:
                await asyncio.wait_for(worker_task, timeout=settings.worker_shutdown_grace_seconds + 2.0)
            except TimeoutError:
                worker_task.cancel()
                with suppress(asyncio.CancelledError):
                    await worker_task
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    app = FastAPI(
        title="SpendGuard AI API",
        version="1.0.0",
        description=(
            "Production-grade Personal Purchase Intelligence & Product Lifecycle Platform. "
            "Features GSTIN mod-36 validation, tiered AI extraction, warranty/return tracking, "
            "repair ledgers, SQL-first NL intelligence, and offline-first sync."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "Idempotency-Key",
            "traceparent",
        ],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware)

    prefix = settings.api_prefix
    app.include_router(auth.router, prefix=prefix)
    app.include_router(receipts.router, prefix=prefix)
    app.include_router(products.router, prefix=prefix)
    app.include_router(intelligence.router, prefix=prefix)
    app.include_router(notifications.router, prefix=prefix)
    app.include_router(sync.router, prefix=prefix)

    @app.get("/health", tags=["health"])
    async def health():
        return {"status": "ok", "service": settings.app_name, "version": "1.0.0"}

    @app.get("/health/ready", tags=["health"])
    async def health_ready():
        from app.middleware import get_redis_limiter
        from app.storage import get_storage

        t0 = time.perf_counter()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        storage_ok = get_storage().check_health()
        redis_lim = get_redis_limiter()
        redis_status = "disabled" if redis_lim is None else ("ok" if await redis_lim.ping() else "unavailable")
        queue_depth = await _get_job_queue_depth()
        status = "ready" if storage_ok else "degraded"
        return {
            "status": status,
            "database": "ok",
            "db_latency_ms": db_ms,
            "storage": settings.storage_backend,
            "storage_writable": storage_ok,
            "redis": redis_status,
            "job_queue": queue_depth,
        }

    @app.get("/metrics", tags=["observability"], dependencies=[Depends(_verify_metrics_access)])
    async def prometheus_metrics(format: str = "prometheus"):
        queue_depth = None
        with suppress(Exception):
            queue_depth = await _get_job_queue_depth()
        if format == "json":
            snap = metrics.snapshot()
            snap["job_queue"] = queue_depth or {}
            return snap
        body = metrics.render_prometheus(queue_depth=queue_depth)
        return Response(
            content=body,
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    return app


app = create_app()
