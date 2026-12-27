"""Idempotent, retry-safe PostgreSQL-backed async job queue (FOR UPDATE SKIP LOCKED)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.models import Job

logger = logging.getLogger("spendguard.jobs")


async def enqueue_job(
    db: AsyncSession,
    job_type: str,
    payload: dict[str, Any],
    *,
    user_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> Job:
    """Enqueue an idempotent job. Duplicate idempotency_key returns existing job."""
    settings = get_settings()
    if idempotency_key:
        existing = await db.execute(select(Job).where(Job.idempotency_key == idempotency_key))
        found = existing.scalar_one_or_none()
        if found is not None:
            return found

    job = Job(
        user_id=user_id,
        job_type=job_type,
        idempotency_key=idempotency_key,
        payload=payload,
        status="pending",
        max_attempts=settings.job_max_attempts,
        run_after=datetime.now(UTC),
    )
    db.add(job)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        if idempotency_key:
            existing = await db.execute(select(Job).where(Job.idempotency_key == idempotency_key))
            found = existing.scalar_one_or_none()
            if found is not None:
                return found
        raise
    return job


async def claim_next_job(db: AsyncSession) -> Job | None:
    """Atomically claim one pending or stale-lease job using SKIP LOCKED on PostgreSQL."""
    settings = get_settings()
    now = datetime.now(UTC)
    lease_cutoff = now - timedelta(seconds=settings.job_lease_seconds)

    # Reclaim any stale running job whose worker crashed mid-flight
    await db.execute(
        update(Job)
        .where(Job.status == "running", Job.locked_at < lease_cutoff)
        .values(status="pending", locked_at=None)
    )

    stmt = (
        select(Job)
        .where(Job.status == "pending", Job.run_after <= now)
        .order_by(Job.run_after.asc(), Job.created_at.asc())
        .limit(1)
    )
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    result = await db.execute(stmt)
    job = result.scalar_one_or_none()
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.locked_at = now
    await db.commit()
    return job


async def execute_job(job: Job) -> None:
    """Dispatch job by type with exponential backoff retry & dead-letter handling."""
    from app.services.receipt_processor import process_receipt_by_id

    try:
        if job.job_type == "process_receipt":
            receipt_id = uuid.UUID(job.payload["receipt_id"])
            async with AsyncSessionLocal() as db:
                await process_receipt_by_id(db, receipt_id)
        else:
            raise ValueError(f"Unknown job type: {job.job_type}")

        async with AsyncSessionLocal() as db:
            res = await db.execute(select(Job).where(Job.id == job.id))
            db_job = res.scalar_one_or_none()
            if db_job:
                db_job.status = "done"
                db_job.locked_at = None
                db_job.last_error = None
                await db.commit()
    except Exception as exc:
        logger.exception("Job %s (%s) failed on attempt %s", job.id, job.job_type, job.attempts)
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(Job).where(Job.id == job.id))
            db_job = res.scalar_one_or_none()
            if db_job:
                db_job.last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
                db_job.locked_at = None
                if db_job.attempts >= db_job.max_attempts:
                    db_job.status = "dead"
                else:
                    # Exponential backoff: 2s, 8s, 32s...
                    delay = 2 * (4 ** max(0, db_job.attempts - 1))
                    db_job.status = "pending"
                    db_job.run_after = datetime.now(UTC) + timedelta(seconds=min(delay, 300))
                await db.commit()


async def worker_loop(stop_event: asyncio.Event) -> None:
    """In-process background worker loop (also runnable as standalone `python -m app.worker`)."""
    settings = get_settings()
    logger.info("SpendGuard background worker started (poll=%.2fs)", settings.worker_poll_interval_seconds)
    while not stop_event.is_set():
        claimed: Job | None = None
        try:
            async with AsyncSessionLocal() as db:
                claimed = await claim_next_job(db)
        except Exception:
            logger.exception("Worker poll error")
        if claimed is not None:
            await execute_job(claimed)
            continue
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=settings.worker_poll_interval_seconds)
    logger.info("SpendGuard background worker stopped")
