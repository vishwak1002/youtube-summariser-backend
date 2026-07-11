from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest

from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.domain.entities import JobStatus


@pytest.fixture
def job_repo() -> SqliteJobRepository:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    return SqliteJobRepository(conn)


@pytest.mark.asyncio
async def test_claim_and_complete(job_repo: SqliteJobRepository):
    await job_repo.enqueue("abc12345678", "https://youtube.com/watch?v=abc12345678")
    assert await job_repo.claim("abc12345678", lease_ttl_sec=1800)
    assert not await job_repo.claim("abc12345678", lease_ttl_sec=1800)
    await job_repo.update_status("abc12345678", JobStatus.COMPLETED)
    job = await job_repo.get("abc12345678")
    assert job is not None
    assert job.status == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_extend_lease(job_repo: SqliteJobRepository):
    await job_repo.enqueue("abc12345678", "https://youtube.com/watch?v=abc12345678")
    await job_repo.claim("abc12345678", lease_ttl_sec=60)
    assert await job_repo.extend_lease("abc12345678", lease_ttl_sec=120)
    job = await job_repo.get("abc12345678")
    assert job is not None
    assert job.lease_expires_at is not None


@pytest.mark.asyncio
async def test_reclaim_stale_job(job_repo: SqliteJobRepository):
    await job_repo.enqueue("abc12345678", "https://youtube.com/watch?v=abc12345678")
    await job_repo.claim("abc12345678", lease_ttl_sec=60)
    # Simulate expired lease
    past = (datetime.utcnow() - timedelta(seconds=120)).replace(microsecond=0).isoformat() + "Z"
    job_repo._conn.execute(
        "UPDATE jobs SET lease_expires_at = ? WHERE video_id = ?",
        (past, "abc12345678"),
    )
    job_repo._conn.commit()
    reclaimed = await job_repo.reclaim_stale()
    assert reclaimed == 1
    job = await job_repo.get("abc12345678")
    assert job is not None
    assert job.status == JobStatus.PENDING
