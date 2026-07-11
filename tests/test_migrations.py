from __future__ import annotations

import sqlite3

import pytest

from ytsummariser.adapters.migrations import current_schema_version, run_migrations
from ytsummariser.adapters.migrations.m001_initial_schema import up as m001_up
from ytsummariser.adapters.sqlite_db import init_schema


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def test_fresh_database_applies_all_migrations(conn: sqlite3.Connection):
    init_schema(conn)
    assert current_schema_version(conn) == 5

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
    }
    assert "schema_migrations" in tables
    assert "transcripts" in tables

    transcript_cols = {row[1] for row in conn.execute("PRAGMA table_info(transcripts)")}
    assert {"char_count", "fetched_at", "updated_at"}.issubset(transcript_cols)

    summary_cols = {row[1] for row in conn.execute("PRAGMA table_info(summaries)")}
    assert {"heading", "summary", "tldr"}.issubset(summary_cols)


def test_upgrade_from_legacy_schema(conn: sqlite3.Connection):
    m001_up(conn)
    conn.execute(
        """
        INSERT INTO videos (video_id, title, channel_id, channel_name, url)
        VALUES ('vid1', 'Title', 'ch', 'Channel', 'https://youtu.be/vid1')
        """
    )
    conn.execute(
        """
        INSERT INTO summaries (video_id, tldr, bullets_json, model_id, full_text, created_at)
        VALUES ('vid1', 'Old tldr', '[]', 'model', 'Old tldr', '2026-01-01T00:00:00Z')
        """
    )
    conn.commit()

    run_migrations(conn)
    assert current_schema_version(conn) == 5

    row = conn.execute(
        "SELECT heading, summary, tldr FROM summaries WHERE video_id = 'vid1'"
    ).fetchone()
    assert row["heading"] == "Old tldr"
    assert row["summary"] == "Old tldr"


def test_migrations_are_idempotent(conn: sqlite3.Connection):
    init_schema(conn)
    init_schema(conn)
    assert current_schema_version(conn) == 5

    versions = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    assert [row[0] for row in versions] == [1, 2, 3, 4, 5]
