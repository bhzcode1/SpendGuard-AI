"""Standalone background worker entrypoint: `python -m app.worker`."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from app.config import get_settings
from app.database import engine
from app.jobs import worker_loop
from app.observability import configure_logging


async def main() -> None:
    settings = get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    logger = logging.getLogger("spendguard.worker")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    logger.info(
        "Starting SpendGuard background worker (storage=%s, concurrency=%d)",
        settings.storage_backend,
        settings.worker_concurrency,
    )
    try:
        await worker_loop(stop)
    finally:
        await engine.dispose()
        logger.info("SpendGuard background worker shut down cleanly.")


if __name__ == "__main__":
    asyncio.run(main())
