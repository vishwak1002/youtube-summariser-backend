from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from ytsummariser.adapters.db_connection import LibsqlConnection
from ytsummariser.adapters.migrations import run_migrations

SKIP_TABLES = {
    "schema_migrations",
    "summaries_fts",
    "sqlite_sequence",
}

# Parent tables before children that reference them via foreign keys.
TABLE_COPY_ORDER = (
    "videos",
    "channels",
    "jobs",
    "batches",
    "transcripts",
    "summaries",
    "batch_items",
)

T = TypeVar("T")


def ordered_table_names(conn: sqlite3.Connection) -> list[str]:
    present = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    present -= SKIP_TABLES
    ordered = [table for table in TABLE_COPY_ORDER if table in present]
    extras = sorted(present - set(ordered))
    return ordered + extras


def remote_has_data(remote: LibsqlConnection) -> bool:
    existing = {
        row[0]
        for row in remote.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    for table in TABLE_COPY_ORDER:
        if table not in existing:
            continue
        row = remote.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        if row and row["n"] > 0:
            return True
    return False


def _column_names(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _run_transaction(dst: LibsqlConnection, action: Callable[[], T]) -> T:
    dst.execute("BEGIN")
    try:
        result = action()
        dst.commit()
        return result
    except Exception:
        dst.execute("ROLLBACK")
        raise


def _copy_table(src: sqlite3.Connection, dst: LibsqlConnection, table: str) -> int:
    columns = _column_names(src, table)
    if not columns:
        return 0
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(columns)
    rows = src.execute(f"SELECT {column_sql} FROM {table}").fetchall()

    def do_copy() -> int:
        dst.execute(f"DELETE FROM {table}")
        for row in rows:
            dst.execute(
                f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",
                tuple(row),
            )
        return len(rows)

    return _run_transaction(dst, do_copy)


def _copy_schema_migrations(src: sqlite3.Connection, dst: LibsqlConnection) -> int:
    versions = src.execute("SELECT version, name, applied_at FROM schema_migrations").fetchall()

    def do_copy() -> int:
        dst.execute("DELETE FROM schema_migrations")
        for version, name, applied_at in versions:
            dst.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, applied_at),
            )
        return len(versions)

    return _run_transaction(dst, do_copy)


def _rebuild_fts(dst: LibsqlConnection) -> int:
    def do_rebuild() -> int:
        dst.execute("DELETE FROM summaries_fts")
        cur = dst.execute(
            """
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
            LEFT JOIN transcripts t ON t.video_id = s.video_id
            """
        )
        return cur.rowcount

    return _run_transaction(dst, do_rebuild)


def plan_migration(source: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in ordered_table_names(source):
        row = source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        counts[table] = int(row[0]) if row else 0
    versions = source.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
    counts["schema_migrations"] = int(versions[0]) if versions else 0
    summaries = source.execute("SELECT COUNT(*) FROM summaries").fetchone()
    counts["summaries_fts"] = int(summaries[0]) if summaries else 0
    return counts


def migrate_to_remote(
    source: Path | sqlite3.Connection,
    remote: LibsqlConnection,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    owns_source = isinstance(source, Path)
    if owns_source:
        if not source.exists():
            raise FileNotFoundError(f"Source database not found: {source}")
        src = sqlite3.connect(source)
        src.row_factory = sqlite3.Row
    else:
        src = source

    try:
        if dry_run:
            return plan_migration(src)

        run_migrations(remote)

        copied: dict[str, int] = {}
        for table in ordered_table_names(src):
            copied[table] = _copy_table(src, remote, table)

        copied["schema_migrations"] = _copy_schema_migrations(src, remote)
        copied["summaries_fts"] = _rebuild_fts(remote)
        return copied
    finally:
        if owns_source:
            src.close()


def migrate(
    source_path: Path,
    turso_url: str,
    auth_token: str,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, int]:
    if dry_run:
        src = sqlite3.connect(source_path)
        src.row_factory = sqlite3.Row
        try:
            return plan_migration(src)
        finally:
            src.close()

    if not turso_url:
        raise ValueError("TURSO_DATABASE_URL or --turso-url is required")
    if not auth_token:
        raise ValueError("TURSO_AUTH_TOKEN or --auth-token is required")

    import libsql

    remote = LibsqlConnection(libsql.connect(database=turso_url, auth_token=auth_token))
    run_migrations(remote)
    if not force and remote_has_data(remote):
        raise RuntimeError(
            "Destination Turso database already contains data. "
            "Re-run with --force to overwrite, or use a fresh database."
        )
    return migrate_to_remote(source_path, remote, dry_run=False)
