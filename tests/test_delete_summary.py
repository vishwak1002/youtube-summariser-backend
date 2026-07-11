from __future__ import annotations

import sqlite3

import pytest

from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.domain.entities import Summary, SummaryBullet, Transcript, TranscriptSource, Video


@pytest.fixture
def repo() -> SqliteSummaryRepository:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    return SqliteSummaryRepository(conn)


def _seed(repo: SqliteSummaryRepository) -> str:
    video_id = "abc12345678"
    video = Video(
        video_id=video_id,
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url=f"https://youtube.com/watch?v={video_id}",
    )
    transcript = Transcript(video_id=video_id, text="hello world", source=TranscriptSource.SUBTITLE)
    summary = Summary(
        video_id=video_id,
        heading="Heading",
        summary="Summary text",
        bullets=tuple(SummaryBullet(text=f"p{i}", timestamp_sec=i * 10) for i in range(5)),
        model_id="test",
    )
    repo._save_sync(video, transcript, summary)  # noqa: SLF001
    return video_id


@pytest.mark.asyncio
async def test_delete_removes_summary_and_transcript(repo: SqliteSummaryRepository):
    video_id = _seed(repo)
    assert await repo.exists(video_id)
    assert await repo.has_transcript(video_id)

    deleted = await repo.delete(video_id)
    assert deleted is True
    assert not await repo.exists(video_id)
    assert not await repo.has_transcript(video_id)
    assert await repo.get_video(video_id) is None


@pytest.mark.asyncio
async def test_delete_missing_summary_returns_false(repo: SqliteSummaryRepository):
    assert await repo.delete("missing") is False
