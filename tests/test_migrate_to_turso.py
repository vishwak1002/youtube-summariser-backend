from __future__ import annotations

import sqlite3

import libsql
import pytest

from ytsummariser.adapters.db_connection import LibsqlConnection
from ytsummariser.adapters.migrate_to_turso import (
    TABLE_COPY_ORDER,
    _run_transaction,
    migrate_to_remote,
    ordered_table_names,
    plan_migration,
    remote_has_data,
)
from ytsummariser.adapters.sqlite_db import init_schema


def _seed_source(conn: sqlite3.Connection) -> None:
    init_schema(conn)
    conn.execute(
        """
        INSERT INTO videos (video_id, title, channel_id, channel_name, url)
        VALUES ('vid1', 'Title', 'ch1', 'Channel', 'https://example.com')
        """
    )
    conn.execute(
        """
        INSERT INTO transcripts (video_id, text, source, language)
        VALUES ('vid1', 'hello world', 'ytdlp', 'en')
        """
    )
    conn.execute(
        """
        INSERT INTO summaries (
            video_id, heading, summary, tldr, bullets_json, model_id, full_text, created_at
        )
        VALUES ('vid1', 'H', 'S', 'T', '[]', 'test', 'full', '2026-01-01T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO batches (
            batch_id, created_at, total_lines, valid_count, enqueued_count,
            skipped_count, invalid_count, status
        )
        VALUES ('b1', '2026-01-01T00:00:00Z', 1, 1, 1, 0, 0, 'completed')
        """
    )
    conn.execute(
        """
        INSERT INTO batch_items (batch_id, line_number, video_id, disposition)
        VALUES ('b1', 1, 'vid1', 'enqueued')
        """
    )
    conn.commit()


@pytest.fixture
def source_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _seed_source(conn)
    return conn


@pytest.fixture
def remote_conn() -> LibsqlConnection:
    return LibsqlConnection(libsql.connect(":memory:"))


def test_ordered_table_names_respects_foreign_key_dependencies(source_conn: sqlite3.Connection):
    names = ordered_table_names(source_conn)
    videos_idx = names.index("videos")
    transcripts_idx = names.index("transcripts")
    summaries_idx = names.index("summaries")
    batches_idx = names.index("batches")
    batch_items_idx = names.index("batch_items")

    assert videos_idx < transcripts_idx
    assert videos_idx < summaries_idx
    assert batches_idx < batch_items_idx
    assert names[: len(TABLE_COPY_ORDER)] == [
        table for table in TABLE_COPY_ORDER if table in set(names)
    ]


def test_plan_migration_reports_source_counts(source_conn: sqlite3.Connection):
    counts = plan_migration(source_conn)
    assert counts["videos"] == 1
    assert counts["transcripts"] == 1
    assert counts["summaries"] == 1
    assert counts["batch_items"] == 1
    assert counts["schema_migrations"] == 5
    assert counts["summaries_fts"] == 1


def test_migrate_to_remote_copies_data_and_rebuilds_fts(
    source_conn: sqlite3.Connection,
    remote_conn: LibsqlConnection,
):
    counts = migrate_to_remote(source_conn, remote_conn)
    assert counts["videos"] == 1
    assert counts["summaries_fts"] == 1

    row = remote_conn.execute("SELECT title FROM videos WHERE video_id = 'vid1'").fetchone()
    assert row is not None
    assert row["title"] == "Title"

    fts = remote_conn.execute(
        "SELECT video_id FROM summaries_fts WHERE summaries_fts MATCH 'hello'"
    ).fetchone()
    assert fts is not None
    assert fts["video_id"] == "vid1"


def test_run_transaction_rolls_back_delete_on_failure(remote_conn: LibsqlConnection):
    init_schema(remote_conn)
    remote_conn.execute(
        """
        INSERT INTO videos (video_id, title, channel_id, channel_name, url)
        VALUES ('existing', 'Old', 'ch1', 'Channel', 'https://example.com')
        """
    )
    remote_conn.commit()

    def failing_copy() -> int:
        remote_conn.execute("DELETE FROM videos")
        raise RuntimeError("insert failed")

    with pytest.raises(RuntimeError, match="insert failed"):
        _run_transaction(remote_conn, failing_copy)

    row = remote_conn.execute("SELECT video_id FROM videos WHERE video_id = 'existing'").fetchone()
    assert row is not None


def test_remote_has_data_detects_existing_rows(remote_conn: LibsqlConnection):
    init_schema(remote_conn)
    assert remote_has_data(remote_conn) is False

    remote_conn.execute(
        """
        INSERT INTO videos (video_id, title, channel_id, channel_name, url)
        VALUES ('vid1', 'Title', 'ch1', 'Channel', 'https://example.com')
        """
    )
    remote_conn.commit()
    assert remote_has_data(remote_conn) is True


def test_remote_has_data_skips_missing_tables(remote_conn: LibsqlConnection):
    from ytsummariser.adapters.migrations.m001_initial_schema import up as m001_up

    m001_up(remote_conn)
    remote_conn.commit()
    assert remote_has_data(remote_conn) is False
