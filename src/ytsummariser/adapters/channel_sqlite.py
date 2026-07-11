from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime

from ytsummariser.adapters.sqlite_db import _now_iso
from ytsummariser.domain.entities import Channel


class SqliteChannelRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def add(self, channel: Channel) -> None:
        await asyncio.to_thread(self._add_sync, channel)

    def _add_sync(self, channel: Channel) -> None:
        sub = channel.subscribed_at.replace(microsecond=0).isoformat() + "Z"
        polled = (
            channel.last_polled_at.replace(microsecond=0).isoformat() + "Z"
            if channel.last_polled_at
            else None
        )
        self._conn.execute(
            """
            INSERT INTO channels (channel_id, name, rss_url, subscribed_at, last_polled_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET name = excluded.name, rss_url = excluded.rss_url
            """,
            (channel.channel_id, channel.name, channel.rss_url, sub, polled),
        )
        self._conn.commit()

    async def get(self, channel_id: str) -> Channel | None:
        return await asyncio.to_thread(self._get_sync, channel_id)

    def _get_sync(self, channel_id: str) -> Channel | None:
        row = self._conn.execute(
            "SELECT channel_id, name, rss_url, subscribed_at, last_polled_at FROM channels WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
        return _row_to_channel(row) if row else None

    async def list_subscribed(self) -> list[Channel]:
        return await asyncio.to_thread(self._list_sync)

    def _list_sync(self) -> list[Channel]:
        rows = self._conn.execute(
            "SELECT channel_id, name, rss_url, subscribed_at, last_polled_at FROM channels ORDER BY name"
        ).fetchall()
        return [_row_to_channel(r) for r in rows]

    async def update_last_polled(self, channel_id: str, when: datetime) -> None:
        await asyncio.to_thread(self._update_polled_sync, channel_id, when)

    def _update_polled_sync(self, channel_id: str, when: datetime) -> None:
        iso = when.replace(microsecond=0).isoformat() + "Z"
        self._conn.execute(
            "UPDATE channels SET last_polled_at = ? WHERE channel_id = ?",
            (iso, channel_id),
        )
        self._conn.commit()

    async def remove(self, channel_id: str) -> bool:
        return await asyncio.to_thread(self._remove_sync, channel_id)

    def _remove_sync(self, channel_id: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM channels WHERE channel_id = ?",
            (channel_id,),
        )
        self._conn.commit()
        return cur.rowcount > 0


def _row_to_channel(row: sqlite3.Row) -> Channel:
    return Channel(
        channel_id=row["channel_id"],
        name=row["name"],
        rss_url=row["rss_url"],
        subscribed_at=datetime.fromisoformat(row["subscribed_at"].replace("Z", "+00:00")).replace(tzinfo=None),
        last_polled_at=(
            datetime.fromisoformat(row["last_polled_at"].replace("Z", "+00:00")).replace(tzinfo=None)
            if row["last_polled_at"]
            else None
        ),
    )
