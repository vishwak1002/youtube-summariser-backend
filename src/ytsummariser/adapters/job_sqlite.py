from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta

from ytsummariser.adapters.sqlite_db import _now_iso
from ytsummariser.domain.entities import JobStatus, ProcessingJob


class SqliteJobRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def enqueue(self, video_id: str, url: str = "") -> ProcessingJob:
        return await asyncio.to_thread(self._enqueue_sync, video_id, url)

    def _enqueue_sync(self, video_id: str, url: str) -> ProcessingJob:
        now = _now_iso()
        existing = self._conn.execute(
            "SELECT video_id, url, status, error, stage, claimed_at, lease_expires_at, updated_at FROM jobs WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        if existing:
            status = JobStatus(existing["status"])
            if status == JobStatus.FAILED:
                now = _now_iso()
                self._conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, url = ?, error = NULL, stage = NULL,
                        claimed_at = NULL, lease_expires_at = NULL, updated_at = ?
                    WHERE video_id = ?
                    """,
                    (JobStatus.PENDING, url or existing["url"], now, video_id),
                )
                self._conn.commit()
                return ProcessingJob(video_id=video_id, status=JobStatus.PENDING)
            return _row_to_job(existing)
        self._conn.execute(
            """
            INSERT INTO jobs (video_id, url, status, error, stage, claimed_at, lease_expires_at, updated_at)
            VALUES (?, ?, ?, NULL, NULL, NULL, NULL, ?)
            """,
            (video_id, url, JobStatus.PENDING, now),
        )
        self._conn.commit()
        return ProcessingJob(video_id=video_id, status=JobStatus.PENDING)

    async def get(self, video_id: str) -> ProcessingJob | None:
        return await asyncio.to_thread(self._get_sync, video_id)

    def _get_sync(self, video_id: str) -> ProcessingJob | None:
        row = self._conn.execute(
            "SELECT video_id, url, status, error, stage, claimed_at, lease_expires_at, updated_at FROM jobs WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        return _row_to_job(row) if row else None

    async def claim(self, video_id: str, lease_ttl_sec: int) -> bool:
        return await asyncio.to_thread(self._claim_sync, video_id, lease_ttl_sec)

    def _claim_sync(self, video_id: str, lease_ttl_sec: int) -> bool:
        now = datetime.utcnow()
        lease_until = now + timedelta(seconds=lease_ttl_sec)
        now_iso = now.replace(microsecond=0).isoformat() + "Z"
        lease_iso = lease_until.replace(microsecond=0).isoformat() + "Z"
        cur = self._conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = 'claimed', claimed_at = ?, lease_expires_at = ?, updated_at = ?
            WHERE video_id = ?
              AND status IN (?, ?, ?)
              AND (lease_expires_at IS NULL OR lease_expires_at < ?)
            """,
            (
                JobStatus.RUNNING,
                now_iso,
                lease_iso,
                now_iso,
                video_id,
                JobStatus.PENDING,
                JobStatus.RUNNING,
                JobStatus.FAILED,
                now_iso,
            ),
        )
        self._conn.commit()
        return cur.rowcount == 1

    async def extend_lease(self, video_id: str, lease_ttl_sec: int) -> bool:
        return await asyncio.to_thread(self._extend_lease_sync, video_id, lease_ttl_sec)

    def _extend_lease_sync(self, video_id: str, lease_ttl_sec: int) -> bool:
        now = datetime.utcnow()
        lease_until = now + timedelta(seconds=lease_ttl_sec)
        now_iso = now.replace(microsecond=0).isoformat() + "Z"
        lease_iso = lease_until.replace(microsecond=0).isoformat() + "Z"
        cur = self._conn.execute(
            """
            UPDATE jobs
            SET lease_expires_at = ?, updated_at = ?
            WHERE video_id = ? AND status = ?
            """,
            (lease_iso, now_iso, video_id, JobStatus.RUNNING),
        )
        self._conn.commit()
        return cur.rowcount == 1

    async def update_status(
        self,
        video_id: str,
        status: str,
        *,
        error: str | None = None,
        stage: str | None = None,
    ) -> None:
        await asyncio.to_thread(self._update_status_sync, video_id, status, error, stage)

    def _update_status_sync(
        self,
        video_id: str,
        status: str,
        error: str | None,
        stage: str | None,
    ) -> None:
        now = _now_iso()
        self._conn.execute(
            """
            UPDATE jobs SET status = ?, error = ?, stage = ?, updated_at = ?
            WHERE video_id = ?
            """,
            (status, error, stage, now, video_id),
        )
        if status in (JobStatus.COMPLETED, JobStatus.FAILED):
            self._conn.execute(
                "UPDATE jobs SET lease_expires_at = NULL WHERE video_id = ?",
                (video_id,),
            )
        self._conn.commit()

    async def reclaim_stale(self) -> int:
        return await asyncio.to_thread(self._reclaim_stale_sync)

    def _reclaim_stale_sync(self) -> int:
        now = _now_iso()
        cur = self._conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = 'reclaimed', claimed_at = NULL, lease_expires_at = NULL, updated_at = ?
            WHERE status = ? AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
            """,
            (JobStatus.PENDING, now, JobStatus.RUNNING, now),
        )
        self._conn.commit()
        return cur.rowcount

    async def list_pending(self, limit: int = 10) -> list[tuple[str, str]]:
        return await asyncio.to_thread(self._list_pending_sync, limit)

    def _list_pending_sync(self, limit: int) -> list[tuple[str, str]]:
        rows = self._conn.execute(
            """
            SELECT video_id, url FROM jobs
            WHERE status = ?
            ORDER BY updated_at ASC
            LIMIT ?
            """,
            (JobStatus.PENDING, limit),
        ).fetchall()
        return [(r["video_id"], r["url"]) for r in rows]

    async def list_active(self, limit: int = 50) -> list[ProcessingJob]:
        return await asyncio.to_thread(self._list_active_sync, limit)

    def _list_active_sync(self, limit: int) -> list[ProcessingJob]:
        rows = self._conn.execute(
            """
            SELECT video_id, url, status, error, stage, claimed_at, lease_expires_at, updated_at
            FROM jobs
            WHERE status IN (?, ?)
            ORDER BY updated_at ASC
            LIMIT ?
            """,
            (JobStatus.PENDING, JobStatus.RUNNING, limit),
        ).fetchall()
        return [_row_to_job(row) for row in rows]

    async def reset_to_pending(self, video_id: str, url: str = "") -> ProcessingJob:
        return await asyncio.to_thread(self._reset_to_pending_sync, video_id, url)

    def _reset_to_pending_sync(self, video_id: str, url: str) -> ProcessingJob:
        now = _now_iso()
        existing = self._conn.execute(
            "SELECT video_id, url FROM jobs WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        resolved_url = url or (existing["url"] if existing else "")
        if existing:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = ?, url = ?, error = NULL, stage = NULL,
                    claimed_at = NULL, lease_expires_at = NULL, updated_at = ?
                WHERE video_id = ?
                """,
                (JobStatus.PENDING, resolved_url, now, video_id),
            )
        else:
            self._conn.execute(
                """
                INSERT INTO jobs (video_id, url, status, error, stage, claimed_at, lease_expires_at, updated_at)
                VALUES (?, ?, ?, NULL, NULL, NULL, NULL, ?)
                """,
                (video_id, resolved_url, JobStatus.PENDING, now),
            )
        self._conn.commit()
        return ProcessingJob(video_id=video_id, status=JobStatus.PENDING)

    async def get_url(self, video_id: str) -> str | None:
        return await asyncio.to_thread(self._get_url_sync, video_id)

    async def prune_orphans(self) -> int:
        return await asyncio.to_thread(self._prune_orphans_sync)

    def _prune_orphans_sync(self) -> int:
        cur = self._conn.execute(
            """
            DELETE FROM jobs
            WHERE video_id NOT IN (SELECT video_id FROM summaries)
            """
        )
        self._conn.commit()
        return cur.rowcount

    def _get_url_sync(self, video_id: str) -> str | None:
        row = self._conn.execute("SELECT url FROM jobs WHERE video_id = ?", (video_id,)).fetchone()
        return row["url"] if row and row["url"] else None


def _row_to_job(row: sqlite3.Row) -> ProcessingJob:
    return ProcessingJob(
        video_id=row["video_id"],
        status=JobStatus(row["status"]),
        error=row["error"],
        stage=row["stage"],
        claimed_at=_parse_dt(row["claimed_at"]),
        lease_expires_at=_parse_dt(row["lease_expires_at"]),
        updated_at=_parse_dt(row["updated_at"]) or datetime.utcnow(),
    )


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
