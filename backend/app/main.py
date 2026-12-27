"""SpendGuard AI — FastAPI Application Entrypoint."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.database import Base, engine
from app.jobs import worker_loop
from app.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.routers import auth, intelligence, notifications, products, receipts, sync

logger = logging.getLogger("spendguard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Ensure storage directory exists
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
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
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
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready", "database": "ok", "storage": settings.storage_backend}

    return app


app = create_app()
