from __future__ import annotations

from ytsummariser.adapters.db_connection import DbConnection


def up(conn: DbConnection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(transcripts)")}
    if "char_count" not in cols:
        conn.execute("ALTER TABLE transcripts ADD COLUMN char_count INTEGER NOT NULL DEFAULT 0")
    if "fetched_at" not in cols:
        conn.execute("ALTER TABLE transcripts ADD COLUMN fetched_at TEXT")
    if "updated_at" not in cols:
        conn.execute("ALTER TABLE transcripts ADD COLUMN updated_at TEXT")
    conn.execute(
        """
        UPDATE transcripts
        SET char_count = LENGTH(text)
        WHERE char_count = 0 AND text != ''
        """
    )
