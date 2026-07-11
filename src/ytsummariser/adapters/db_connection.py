from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any


class DbRow(Mapping[str | int, Any]):
    """Mapping row compatible with sqlite3.Row indexing by name or position."""

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        self._columns = list(columns)
        self._values = list(values)

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        try:
            return self._values[self._columns.index(key)]
        except ValueError as exc:
            raise KeyError(key) from exc

    def __iter__(self):
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._values)

    def keys(self):
        return self._columns


class _DbCursor:
    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    def _wrap_row(self, row: Sequence[Any] | None) -> DbRow | None:
        if row is None:
            return None
        description = self._cursor.description
        if not description:
            return DbRow([], row)
        columns = [column[0] for column in description]
        return DbRow(columns, row)

    def fetchone(self) -> DbRow | None:
        return self._wrap_row(self._cursor.fetchone())

    def fetchall(self) -> list[DbRow]:
        return [wrapped for row in self._cursor.fetchall() if (wrapped := self._wrap_row(row))]

    def fetchmany(self, size: int | None = None) -> list[DbRow]:
        rows = self._cursor.fetchmany(size) if size is not None else self._cursor.fetchmany()
        return [wrapped for row in rows if (wrapped := self._wrap_row(row))]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row

    @property
    def lastrowid(self) -> int:
        return self._cursor.lastrowid

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount


class LibsqlConnection:
    """Wrap libsql connections so repositories can use sqlite3.Row-style access."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        self._conn.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _DbCursor:
        return _DbCursor(self._conn.execute(sql, params))

    def executescript(self, sql: str) -> None:
        self._conn.executescript(sql)

    def commit(self) -> None:
        self._conn.commit()

    def sync(self) -> None:
        self._conn.sync()


DbConnection = sqlite3.Connection | LibsqlConnection
