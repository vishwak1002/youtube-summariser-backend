from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import dataclass

from ytsummariser.adapters.sqlite_db import _now_iso


@dataclass(frozen=True)
class BatchRecord:
    batch_id: str
    created_at: str
    source_filename: str | None
    force: bool
    total_lines: int
    valid_count: int
    enqueued_count: int
    skipped_count: int
    invalid_count: int
    status: str


@dataclass(frozen=True)
class BatchItemRecord:
    batch_id: str
    line_number: int
    video_id: str | None
    disposition: str
    detail: str | None


class SqliteBatchRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def create(
        self,
        batch_id: str,
        *,
        source_filename: str | None,
        force: bool,
        total_lines: int,
        valid_count: int,
        enqueued_count: int,
        skipped_count: int,
        invalid_count: int,
    ) -> BatchRecord:
        return await asyncio.to_thread(
            self._create_sync,
            batch_id,
            source_filename,
            force,
            total_lines,
            valid_count,
            enqueued_count,
            skipped_count,
            invalid_count,
        )

    def _create_sync(
        self,
        batch_id: str,
        source_filename: str | None,
        force: bool,
        total_lines: int,
        valid_count: int,
        enqueued_count: int,
        skipped_count: int,
        invalid_count: int,
    ) -> BatchRecord:
        created_at = _now_iso()
        self._conn.execute(
            """
            INSERT INTO batches (
                batch_id, created_at, source_filename, force,
                total_lines, valid_count, enqueued_count, skipped_count,
                invalid_count, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                created_at,
                source_filename,
                1 if force else 0,
                total_lines,
                valid_count,
                enqueued_count,
                skipped_count,
                invalid_count,
                "processing",
            ),
        )
        self._conn.commit()
        return BatchRecord(
            batch_id=batch_id,
            created_at=created_at,
            source_filename=source_filename,
            force=force,
            total_lines=total_lines,
            valid_count=valid_count,
            enqueued_count=enqueued_count,
            skipped_count=skipped_count,
            invalid_count=invalid_count,
            status="processing",
        )

    async def create_with_items(
        self,
        batch_id: str,
        *,
        source_filename: str | None,
        force: bool,
        total_lines: int,
        valid_count: int,
        enqueued_count: int,
        skipped_count: int,
        invalid_count: int,
        items: list[BatchItemRecord],
    ) -> BatchRecord:
        return await asyncio.to_thread(
            self._create_with_items_sync,
            batch_id,
            source_filename,
            force,
            total_lines,
            valid_count,
            enqueued_count,
            skipped_count,
            invalid_count,
            items,
        )

    def _create_with_items_sync(
        self,
        batch_id: str,
        source_filename: str | None,
        force: bool,
        total_lines: int,
        valid_count: int,
        enqueued_count: int,
        skipped_count: int,
        invalid_count: int,
        items: list[BatchItemRecord],
    ) -> BatchRecord:
        created_at = _now_iso()
        self._conn.execute("BEGIN")
        try:
            self._conn.execute(
                """
                INSERT INTO batches (
                    batch_id, created_at, source_filename, force,
                    total_lines, valid_count, enqueued_count, skipped_count,
                    invalid_count, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    created_at,
                    source_filename,
                    1 if force else 0,
                    total_lines,
                    valid_count,
                    enqueued_count,
                    skipped_count,
                    invalid_count,
                    "processing",
                ),
            )
            if items:
                self._conn.executemany(
                    """
                    INSERT INTO batch_items (batch_id, line_number, video_id, disposition, detail)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (item.batch_id, item.line_number, item.video_id, item.disposition, item.detail)
                        for item in items
                    ],
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return BatchRecord(
            batch_id=batch_id,
            created_at=created_at,
            source_filename=source_filename,
            force=force,
            total_lines=total_lines,
            valid_count=valid_count,
            enqueued_count=enqueued_count,
            skipped_count=skipped_count,
            invalid_count=invalid_count,
            status="processing",
        )

    async def add_items(self, items: list[BatchItemRecord]) -> None:
        await asyncio.to_thread(self._add_items_sync, items)

    def _add_items_sync(self, items: list[BatchItemRecord]) -> None:
        self._conn.executemany(
            """
            INSERT INTO batch_items (batch_id, line_number, video_id, disposition, detail)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (item.batch_id, item.line_number, item.video_id, item.disposition, item.detail)
                for item in items
            ],
        )
        self._conn.commit()

    async def get(self, batch_id: str) -> BatchRecord | None:
        return await asyncio.to_thread(self._get_sync, batch_id)

    def _get_sync(self, batch_id: str) -> BatchRecord | None:
        row = self._conn.execute(
            """
            SELECT batch_id, created_at, source_filename, force,
                   total_lines, valid_count, enqueued_count, skipped_count,
                   invalid_count, status
            FROM batches WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()
        return _row_to_batch(row) if row else None

    async def list_items(self, batch_id: str) -> list[BatchItemRecord]:
        return await asyncio.to_thread(self._list_items_sync, batch_id)

    def _list_items_sync(self, batch_id: str) -> list[BatchItemRecord]:
        rows = self._conn.execute(
            """
            SELECT batch_id, line_number, video_id, disposition, detail
            FROM batch_items
            WHERE batch_id = ?
            ORDER BY line_number ASC
            """,
            (batch_id,),
        ).fetchall()
        return [_row_to_item(row) for row in rows]

    async def set_status(self, batch_id: str, status: str) -> None:
        await asyncio.to_thread(self._set_status_sync, batch_id, status)

    def _set_status_sync(self, batch_id: str, status: str) -> None:
        self._conn.execute(
            "UPDATE batches SET status = ? WHERE batch_id = ?",
            (status, batch_id),
        )
        self._conn.commit()


def _row_to_batch(row: sqlite3.Row) -> BatchRecord:
    return BatchRecord(
        batch_id=row["batch_id"],
        created_at=row["created_at"],
        source_filename=row["source_filename"],
        force=bool(row["force"]),
        total_lines=row["total_lines"],
        valid_count=row["valid_count"],
        enqueued_count=row["enqueued_count"],
        skipped_count=row["skipped_count"],
        invalid_count=row["invalid_count"],
        status=row["status"],
    )


def _row_to_item(row: sqlite3.Row) -> BatchItemRecord:
    return BatchItemRecord(
        batch_id=row["batch_id"],
        line_number=row["line_number"],
        video_id=row["video_id"],
        disposition=row["disposition"],
        detail=row["detail"],
    )
