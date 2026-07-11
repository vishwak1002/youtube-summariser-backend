from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ytsummariser.adapters.db_connection import LibsqlConnection
from ytsummariser.adapters.sqlite_db import connect, database_description
from ytsummariser.config import Settings


def test_settings_loads_turso_from_yaml(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        """
database:
  path: "~/.ytsummariser/data.db"
  turso:
    url: "libsql://example-org.turso.io"
    auth_token: "yaml-token"
    remote_only: true
    sync_interval: 30
"""
    )
    settings = Settings.from_yaml(config)
    assert settings.turso_url == "libsql://example-org.turso.io"
    assert settings.turso_auth_token == "yaml-token"
    assert settings.turso_remote_only is True
    assert settings.turso_sync_interval == 30
    assert settings.resolved_turso_auth_token() == "yaml-token"
    assert "turso remote" in database_description(settings)


def test_settings_turso_env_fallback(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://env-db.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "env-token")

    settings = Settings.from_yaml(tmp_path / "missing.yaml")
    assert settings.turso_url == "libsql://env-db.turso.io"
    assert settings.resolved_turso_auth_token() == "env-token"


def test_dbrow_raises_keyerror_for_missing_column():
    import libsql

    conn = LibsqlConnection(libsql.connect(":memory:"))
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.execute("INSERT INTO t (id) VALUES (1)")
    conn.commit()
    row = conn.execute("SELECT id FROM t").fetchone()
    assert row is not None
    with pytest.raises(KeyError):
        _ = row["missing"]


def test_libsql_connection_wraps_rows_like_sqlite():
    import libsql

    conn = LibsqlConnection(libsql.connect(":memory:"))
    conn.execute("CREATE TABLE t (id INTEGER, name TEXT)")
    conn.execute("INSERT INTO t (id, name) VALUES (?, ?)", (1, "alice"))
    conn.commit()
    row = conn.execute("SELECT id, name FROM t").fetchone()
    assert row is not None
    assert row["name"] == "alice"
    assert row[0] == 1


def test_libsql_cursor_is_iterable():
    import libsql

    conn = LibsqlConnection(libsql.connect(":memory:"))
    conn.execute("CREATE TABLE t (id INTEGER, name TEXT)")
    conn.execute("INSERT INTO t (id, name) VALUES (1, 'alice'), (2, 'bob')")
    conn.commit()
    names = {row[1] for row in conn.execute("SELECT id, name FROM t ORDER BY id")}
    assert names == {"alice", "bob"}


def test_connect_local_still_uses_sqlite_row(tmp_path: Path):
    db_path = tmp_path / "local.db"
    settings = Settings(database_path=db_path)
    conn = connect(settings)
    assert isinstance(conn, sqlite3.Connection)
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
