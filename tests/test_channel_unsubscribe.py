from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from ytsummariser.adapters.migrations.m001_initial_schema import up as migrate_up
from ytsummariser.adapters.channel_sqlite import SqliteChannelRepository
from ytsummariser.domain.entities import Channel


@pytest.fixture
def repo() -> SqliteChannelRepository:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    migrate_up(conn)
    return SqliteChannelRepository(conn)


@pytest.mark.asyncio
async def test_remove_subscribed_channel(repo: SqliteChannelRepository) -> None:
    channel = Channel(
        channel_id="UC123",
        name="Test Channel",
        rss_url="https://example.com/feed",
        subscribed_at=datetime(2026, 1, 1),
    )
    await repo.add(channel)
    assert await repo.get("UC123") is not None

    removed = await repo.remove("UC123")
    assert removed is True
    assert await repo.get("UC123") is None
    assert await repo.list_subscribed() == []


@pytest.mark.asyncio
async def test_remove_unknown_channel_returns_false(repo: SqliteChannelRepository) -> None:
    assert await repo.remove("missing") is False
