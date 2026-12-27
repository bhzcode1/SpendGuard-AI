"""Standalone background worker entrypoint: `python -m app.worker`."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from app.jobs import worker_loop


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    await worker_loop(stop)


if __name__ == "__main__":
    asyncio.run(main())
