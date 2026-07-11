from __future__ import annotations

from ytsummariser.adapters.db_connection import DbConnection


def up(conn: DbConnection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS batches (
            batch_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            source_filename TEXT,
            force INTEGER NOT NULL DEFAULT 0,
            total_lines INTEGER NOT NULL,
            valid_count INTEGER NOT NULL,
            enqueued_count INTEGER NOT NULL,
            skipped_count INTEGER NOT NULL,
            invalid_count INTEGER NOT NULL,
            status TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS batch_items (
            batch_id TEXT NOT NULL,
            line_number INTEGER NOT NULL,
            video_id TEXT,
            disposition TEXT NOT NULL,
            detail TEXT,
            PRIMARY KEY (batch_id, line_number),
            FOREIGN KEY (batch_id) REFERENCES batches(batch_id) ON DELETE CASCADE
        )
        """
    )
