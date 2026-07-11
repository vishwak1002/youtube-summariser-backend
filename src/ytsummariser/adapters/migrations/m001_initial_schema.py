from __future__ import annotations

from ytsummariser.adapters.db_connection import DbConnection


def up(conn: DbConnection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            channel_name TEXT NOT NULL,
            url TEXT NOT NULL,
            published_at TEXT,
            duration_sec INTEGER
        );

        CREATE TABLE IF NOT EXISTS transcripts (
            video_id TEXT PRIMARY KEY REFERENCES videos(video_id),
            text TEXT NOT NULL,
            source TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'en'
        );

        CREATE TABLE IF NOT EXISTS summaries (
            video_id TEXT PRIMARY KEY REFERENCES videos(video_id),
            tldr TEXT NOT NULL DEFAULT '',
            bullets_json TEXT NOT NULL,
            model_id TEXT NOT NULL,
            full_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS jobs (
            video_id TEXT PRIMARY KEY,
            url TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            error TEXT,
            stage TEXT,
            claimed_at TEXT,
            lease_expires_at TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS channels (
            channel_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            rss_url TEXT NOT NULL,
            subscribed_at TEXT NOT NULL,
            last_polled_at TEXT
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS summaries_fts USING fts5(
            video_id UNINDEXED,
            title,
            channel_name,
            tldr,
            full_text,
            transcript,
            content='',
            tokenize='porter unicode61'
        );
        """
    )
