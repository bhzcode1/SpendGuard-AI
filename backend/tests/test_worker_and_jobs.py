"""Tests for worker concurrency, atomic claiming, fencing, retry backoff, and stale-lease dead-letter recovery."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.jobs import claim_next_job, complete_job, enqueue_job, fail_job, recover_stale_jobs
from app.models import Job


@pytest.mark.asyncio
async def test_idempotent_enqueue_and_fenced_completion():
    idem = f"idem-job-{uuid.uuid4().hex}"
    async with AsyncSessionLocal() as db:
        j1 = await enqueue_job(db, "process_receipt", {"receipt_id": str(uuid.uuid4())}, idempotency_key=idem)
        j2 = await enqueue_job(db, "process_receipt", {"receipt_id": str(uuid.uuid4())}, idempotency_key=idem)
        await db.commit()
        assert j1.id == j2.id

    async with AsyncSessionLocal() as db:
        claimed = await claim_next_job(db, worker_id="worker-A")
        assert claimed is not None
        assert claimed.status == "running"
        assert claimed.locked_by == "worker-A"
        assert claimed.attempts == 1

    # Wrong worker token MUST NOT be able to complete or fail the job
    async with AsyncSessionLocal() as db:
        assert await complete_job(db, claimed.id, worker_id="worker-STALE") is False
        assert await fail_job(db, claimed.id, worker_id="worker-STALE", error="stale") is None

    # Correct worker completes cleanly
    async with AsyncSessionLocal() as db:
        assert await complete_job(db, claimed.id, worker_id="worker-A") is True
        row = (await db.execute(select(Job).where(Job.id == claimed.id))).scalar_one()
        assert row.status == "done"
        assert row.locked_by is None
        await db.delete(row)
        await db.commit()


@pytest.mark.asyncio
async def test_concurrent_workers_never_double_claim():
    job_ids: list[uuid.UUID] = []
    async with AsyncSessionLocal() as db:
        for i in range(6):
            j = await enqueue_job(
                db,
                "process_receipt",
                {"receipt_id": str(uuid.uuid4()), "idx": i},
                idempotency_key=f"conc-{uuid.uuid4().hex}-{i}",
            )
            job_ids.append(j.id)
        await db.commit()

    async def _claim_all(wid: str) -> list[uuid.UUID]:
        got: list[uuid.UUID] = []
        while True:
            async with AsyncSessionLocal() as db:
                j = await claim_next_job(db, worker_id=wid)
            if j is None:
                break
            got.append(j.id)
        return got

    r1, r2, r3 = await asyncio.gather(_claim_all("w1"), _claim_all("w2"), _claim_all("w3"))
    all_claimed = r1 + r2 + r3
    # No duplicates claimed across 3 concurrent workers
    assert len(all_claimed) == len(set(all_claimed))
    assert set(job_ids).issubset(set(all_claimed))

    async with AsyncSessionLocal() as db:
        for jid in all_claimed:
            row = (await db.execute(select(Job).where(Job.id == jid))).scalar_one_or_none()
            if row:
                await db.delete(row)
        await db.commit()


@pytest.mark.asyncio
async def test_stale_lease_recovery_requeues_and_dead_letters_max_attempts():
    stale_time = datetime.now(UTC) - timedelta(minutes=10)
    requeue_id = uuid.uuid4()
    dead_id = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        db.add(
            Job(
                id=requeue_id,
                job_type="process_receipt",
                payload={"receipt_id": str(uuid.uuid4())},
                status="running",
                attempts=1,
                max_attempts=3,
                locked_at=stale_time,
                locked_by="crashed-worker-1",
            )
        )
        db.add(
            Job(
                id=dead_id,
                job_type="process_receipt",
                payload={"receipt_id": str(uuid.uuid4())},
                status="running",
                attempts=3,
                max_attempts=3,
                locked_at=stale_time,
                locked_by="crashed-worker-2",
            )
        )
        await db.commit()

    async with AsyncSessionLocal() as db:
        requeued, dead = await recover_stale_jobs(db)
        assert requeued >= 1
        assert dead >= 1
        j_req = (await db.execute(select(Job).where(Job.id == requeue_id))).scalar_one()
        j_dead = (await db.execute(select(Job).where(Job.id == dead_id))).scalar_one()
        assert j_req.status == "pending" and j_req.locked_by is None
        assert j_dead.status == "dead" and j_dead.locked_by is None
        await db.delete(j_req)
        await db.delete(j_dead)
        await db.commit()


@pytest.mark.asyncio
async def test_fail_job_backoff_and_dead_letter():
    jid = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        db.add(
            Job(
                id=jid,
                job_type="process_receipt",
                payload={"receipt_id": str(uuid.uuid4())},
                status="running",
                attempts=1,
                max_attempts=2,
                locked_at=datetime.now(UTC),
                locked_by="w-retry",
            )
        )
        await db.commit()

    async with AsyncSessionLocal() as db:
        s1 = await fail_job(db, jid, "w-retry", "transient error")
        assert s1 == "pending"
        j = (await db.execute(select(Job).where(Job.id == jid))).scalar_one()
        assert j.run_after > datetime.now(UTC)
        # Force second attempt running & fail -> must transition to dead
        j.status = "running"
        j.attempts = 2
        j.locked_by = "w-retry"
        await db.commit()

    async with AsyncSessionLocal() as db:
        s2 = await fail_job(db, jid, "w-retry", "permanent failure")
        assert s2 == "dead"
        j = (await db.execute(select(Job).where(Job.id == jid))).scalar_one()
        await db.delete(j)
        await db.commit()
