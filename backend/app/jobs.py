"""Idempotent, fenced, retry-safe PostgreSQL-backed async job queue (FOR UPDATE SKIP LOCKED)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.models import Job
from app.observability import metrics

logger = logging.getLogger("spendguard.jobs")


def make_worker_id() -> str:
    """Generate a unique worker fencing identifier."""
    host = socket.gethostname()[:32]
    return f"{host}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


async def enqueue_job(
    db: AsyncSession,
    job_type: str,
    payload: dict[str, Any],
    *,
    user_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> Job:
    """Enqueue an idempotent job using a SAVEPOINT so races never abort the caller's transaction."""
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
    try:
        async with db.begin_nested():
            db.add(job)
            await db.flush()
    except IntegrityError:
        if idempotency_key:
            existing = await db.execute(select(Job).where(Job.idempotency_key == idempotency_key))
            found = existing.scalar_one_or_none()
            if found is not None:
                return found
        raise
    return job


async def recover_stale_jobs(db: AsyncSession) -> tuple[int, int]:
    """Recover expired job leases.

    Jobs that already exhausted `max_attempts` are moved to `dead` (prevents infinite crash loops).
    Remaining stale jobs return to `pending` with backoff so another worker can retry them safely.
    Returns `(requeued_count, dead_lettered_count)`.
    """
    settings = get_settings()
    now = datetime.now(UTC)
    lease_cutoff = now - timedelta(seconds=settings.job_lease_seconds)

    dead_res = await db.execute(
        update(Job)
        .where(
            Job.status == "running",
            Job.locked_at < lease_cutoff,
            Job.attempts >= Job.max_attempts,
        )
        .values(
            status="dead",
            locked_at=None,
            locked_by=None,
            last_error="Lease expired after reaching max_attempts",
            updated_at=now,
        )
    )
    requeue_res = await db.execute(
        update(Job)
        .where(
            Job.status == "running",
            Job.locked_at < lease_cutoff,
            Job.attempts < Job.max_attempts,
        )
        .values(
            status="pending",
            locked_at=None,
            locked_by=None,
            run_after=now,
            last_error="Recovered from expired worker lease",
            updated_at=now,
        )
    )
    await db.commit()
    requeued = int(requeue_res.rowcount or 0)
    dead = int(dead_res.rowcount or 0)
    if requeued or dead:
        metrics.record_job_event("recovered", requeued)
        metrics.record_job_event("dead_lettered", dead)
        logger.warning("Recovered stale jobs: requeued=%d dead=%d", requeued, dead)
    return requeued, dead


async def claim_next_job(db: AsyncSession, worker_id: str | None = None) -> Job | None:
    """Atomically claim one pending job using FOR UPDATE SKIP LOCKED on PostgreSQL."""
    wid = worker_id or make_worker_id()
    now = datetime.now(UTC)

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
    job.locked_by = wid
    job.updated_at = now
    await db.commit()
    await db.refresh(job)
    metrics.record_job_event("claimed")
    return job


async def complete_job(db: AsyncSession, job_id: uuid.UUID, worker_id: str) -> bool:
    """Mark job done only if this worker still holds the active fence (`locked_by`)."""
    now = datetime.now(UTC)
    res = await db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
        .values(status="done", locked_at=None, locked_by=None, last_error=None, updated_at=now)
    )
    await db.commit()
    ok = (res.rowcount or 0) == 1
    if ok:
        metrics.record_job_event("completed")
    return ok


async def fail_job(
    db: AsyncSession,
    job_id: uuid.UUID,
    worker_id: str,
    error: str,
) -> str | None:
    """Retry with exponential backoff or dead-letter, fenced by `locked_by`."""
    res = await db.execute(
        select(Job).where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
    )
    db_job = res.scalar_one_or_none()
    if db_job is None:
        return None

    now = datetime.now(UTC)
    db_job.last_error = error[:500]
    db_job.locked_at = None
    db_job.locked_by = None
    db_job.updated_at = now
    if db_job.attempts >= db_job.max_attempts:
        db_job.status = "dead"
    else:
        delay = min(300, 2 * (4 ** max(0, db_job.attempts - 1)))
        db_job.status = "pending"
        db_job.run_after = now + timedelta(seconds=delay)
    new_status = db_job.status
    await db.commit()
    metrics.record_job_event("dead_lettered" if new_status == "dead" else "retried")
    return new_status


async def execute_job(job: Job, worker_id: str | None = None) -> bool:
    """Dispatch job by type with worker fencing, exponential backoff, and dead-letter handling."""
    from app.services.receipt_processor import process_receipt_by_id

    wid = worker_id or job.locked_by or ""
    try:
        if job.job_type == "process_receipt":
            receipt_id = uuid.UUID(job.payload["receipt_id"])
            async with AsyncSessionLocal() as db:
                await process_receipt_by_id(db, receipt_id)
        else:
            raise ValueError(f"Unknown job type: {job.job_type}")

        async with AsyncSessionLocal() as db:
            fenced_ok = await complete_job(db, job.id, wid)
            if not fenced_ok:
                logger.warning("Job %s completion ignored: fence %s no longer owned", job.id, wid)
            return fenced_ok
    except Exception as exc:
        logger.exception("Job %s (%s) failed on attempt %s", job.id, job.job_type, job.attempts)
        async with AsyncSessionLocal() as db:
            await fail_job(db, job.id, wid, f"{type(exc).__name__}: {str(exc)[:450]}")
        return False


async def worker_loop(
    stop_event: asyncio.Event,
    *,
    worker_id: str | None = None,
    concurrency: int | None = None,
) -> None:
    """Concurrent, gracefully draining background worker loop (`python -m app.worker`)."""
    settings = get_settings()
    base_wid = worker_id or make_worker_id()
    max_conc = max(1, concurrency or settings.worker_concurrency)
    sem = asyncio.Semaphore(max_conc)
    in_flight: set[asyncio.Task[bool]] = set()
    last_recover = 0.0

    logger.info(
        "SpendGuard worker started id=%s concurrency=%d poll=%.2fs lease=%ds",
        base_wid,
        max_conc,
        settings.worker_poll_interval_seconds,
        settings.job_lease_seconds,
    )

    async def _run_guarded(claimed_job: Job, slot_wid: str) -> bool:
        try:
            return await execute_job(claimed_job, worker_id=slot_wid)
        finally:
            sem.release()

    try:
        while not stop_event.is_set():
            # Periodically recover stale/crashed leases (every 30s) without hammering every poll
            now_mono = asyncio.get_running_loop().time()
            if now_mono - last_recover >= 30.0:
                last_recover = now_mono
                try:
                    async with AsyncSessionLocal() as db:
                        await recover_stale_jobs(db)
                except Exception:
                    logger.exception("Stale job recovery error")

            # Acquire a concurrency slot before claiming so jobs never sit locked in memory
            await sem.acquire()
            if stop_event.is_set():
                sem.release()
                break

            claimed: Job | None = None
            slot_wid = f"{base_wid}:{uuid.uuid4().hex[:6]}"
            try:
                async with AsyncSessionLocal() as db:
                    claimed = await claim_next_job(db, worker_id=slot_wid)
            except Exception:
                logger.exception("Worker poll error")

            if claimed is not None:
                task = asyncio.create_task(_run_guarded(claimed, slot_wid))
                in_flight.add(task)
                task.add_done_callback(in_flight.discard)
                continue

            sem.release()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=settings.worker_poll_interval_seconds)
    finally:
        if in_flight:
            logger.info("Draining %d in-flight job(s) (grace=%.1fs)", len(in_flight), settings.worker_shutdown_grace_seconds)
            done, pending = await asyncio.wait(in_flight, timeout=settings.worker_shutdown_grace_seconds)
            for p in pending:
                p.cancel()
            if pending:
                logger.warning("Cancelled %d job(s) after shutdown grace timeout; lease recovery will reclaim.", len(pending))
            _ = done
        logger.info("SpendGuard worker stopped id=%s", base_wid)
