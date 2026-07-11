from __future__ import annotations

from ytsummariser.adapters.db_connection import DbConnection


def up(conn: DbConnection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(summaries)")}
    if "heading" not in cols:
        conn.execute("ALTER TABLE summaries ADD COLUMN heading TEXT NOT NULL DEFAULT ''")
    if "summary" not in cols:
        conn.execute("ALTER TABLE summaries ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
    conn.execute(
        """
        UPDATE summaries
        SET heading = tldr
        WHERE heading = '' AND tldr IS NOT NULL AND tldr != ''
        """
    )
    conn.execute(
        """
        UPDATE summaries
        SET summary = tldr
        WHERE summary = '' AND tldr IS NOT NULL AND tldr != ''
        """
    )
