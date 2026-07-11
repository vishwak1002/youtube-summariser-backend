from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ytsummariser.adapters.migrations import (
    m001_initial_schema,
    m002_summary_fields,
    m003_transcript_metadata,
    m004_batches,
    m005_fts_content_table,
)

from ytsummariser.adapters.db_connection import DbConnection

MigrationFn = Callable[[DbConnection], None]


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: MigrationFn


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "initial_schema", m001_initial_schema.up),
    Migration(2, "summary_heading_summary", m002_summary_fields.up),
    Migration(3, "transcript_metadata", m003_transcript_metadata.up),
    Migration(4, "batches", m004_batches.up),
    Migration(5, "fts_content_table", m005_fts_content_table.up),
)


def run_migrations(conn: DbConnection) -> None:
    _ensure_migrations_table(conn)
    applied = _applied_versions(conn)
    for migration in MIGRATIONS:
        if migration.version in applied:
            continue
        migration.up(conn)
        _record_migration(conn, migration)
    conn.commit()


def current_schema_version(conn: DbConnection) -> int:
    _ensure_migrations_table(conn)
    applied = _applied_versions(conn)
    return max(applied) if applied else 0


def _ensure_migrations_table(conn: DbConnection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _applied_versions(conn: DbConnection) -> set[int]:
    rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    return {int(row[0]) for row in rows}


def _record_migration(conn: DbConnection, migration: Migration) -> None:
    applied_at = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    conn.execute(
        "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
        (migration.version, migration.name, applied_at),
    )
