from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ytsummariser.adapters.db_connection import DbConnection, LibsqlConnection
from ytsummariser.adapters.migrations import run_migrations
from ytsummariser.config import Settings


def connect(settings: Settings) -> DbConnection:
    token = settings.resolved_turso_auth_token()
    if settings.turso_url:
        return _connect_turso(settings, token)
    return _connect_local(settings.database_path)


def database_description(settings: Settings) -> str:
    if not settings.turso_url:
        return f"local sqlite at {settings.database_path}"
    if settings.turso_remote_only:
        return f"turso remote ({settings.turso_url})"
    return f"turso embedded replica (local {settings.database_path}, remote {settings.turso_url})"


def init_schema(conn: DbConnection) -> None:
    """Apply all pending schema migrations."""
    run_migrations(conn)


def _connect_local(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _connect_turso(settings: Settings, auth_token: str) -> LibsqlConnection:
    import libsql

    if not auth_token:
        raise ValueError(
            "Turso auth token is required when turso_url is set. "
            "Set YTS_TURSO_AUTH_TOKEN or TURSO_AUTH_TOKEN."
        )

    if settings.turso_remote_only:
        conn = libsql.connect(database=settings.turso_url, auth_token=auth_token)
        return LibsqlConnection(conn)

    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {
        "sync_url": settings.turso_url,
        "auth_token": auth_token,
    }
    if settings.turso_sync_interval is not None:
        kwargs["sync_interval"] = settings.turso_sync_interval
    conn = libsql.connect(str(settings.database_path), **kwargs)
    return LibsqlConnection(conn)


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
