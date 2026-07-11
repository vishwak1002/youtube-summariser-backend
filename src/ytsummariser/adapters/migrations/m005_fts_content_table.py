from __future__ import annotations

from ytsummariser.adapters.db_connection import DbConnection


def up(conn: DbConnection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS summaries_fts;

        CREATE VIRTUAL TABLE summaries_fts USING fts5(
            video_id UNINDEXED,
            title,
            channel_name,
            tldr,
            full_text,
            transcript,
            tokenize='porter unicode61'
        );

        INSERT INTO summaries_fts (video_id, title, channel_name, tldr, full_text, transcript)
        SELECT
            s.video_id,
            v.title,
            v.channel_name,
            COALESCE(NULLIF(s.heading, ''), s.tldr),
            s.full_text,
            COALESCE(t.text, '')
        FROM summaries s
        JOIN videos v ON v.video_id = s.video_id
        LEFT JOIN transcripts t ON t.video_id = s.video_id;
        """
    )
