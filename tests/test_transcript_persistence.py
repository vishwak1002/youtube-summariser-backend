from __future__ import annotations

import sqlite3
from unittest.mock import AsyncMock

import pytest

from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.application.summarize_video import SummarizeVideo
from ytsummariser.domain.entities import (
    JobStatus,
    Summary,
    SummaryBullet,
    Transcript,
    TranscriptSource,
    Video,
)


@pytest.fixture
def repos() -> tuple[SqliteSummaryRepository, SqliteJobRepository, sqlite3.Connection]:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    return SqliteSummaryRepository(conn), SqliteJobRepository(conn), conn


def _video() -> Video:
    return Video(
        video_id="abc12345678",
        title="Test Video",
        channel_id="UCtest",
        channel_name="Test Channel",
        url="https://www.youtube.com/watch?v=abc12345678",
    )


def _transcript() -> Transcript:
    return Transcript(
        video_id="abc12345678",
        text="word " * 100,
        source=TranscriptSource.SUBTITLE,
    )


def _summary() -> Summary:
    return Summary(
        video_id="abc12345678",
        heading="Heading",
        summary="Detailed summary.",
        bullets=(SummaryBullet(text="Point", timestamp_sec=10),) * 5,
        model_id="test-model",
    )


@pytest.mark.asyncio
async def test_save_transcript_persists_metadata(repos: tuple):
    summaries, _, _ = repos
    video = _video()
    transcript = _transcript()

    await summaries.save_transcript(video, transcript)
    detail = await summaries.get_transcript_detail(video.video_id)

    assert detail is not None
    assert detail["char_count"] == len(transcript.text)
    assert detail["fetched_at"] is not None
    assert detail["updated_at"] is not None
    assert detail["text"] == transcript.text


@pytest.mark.asyncio
async def test_transcript_survives_summarize_failure(repos: tuple):
    summaries, jobs, _ = repos
    video = _video()
    transcript = _transcript()

    await summaries.save_video(video)
    await summaries.save_transcript(video, transcript)

    summarizer = AsyncMock()
    summarizer.summarize.side_effect = RuntimeError("LLM failed")

    use_case = SummarizeVideo(
        transcript_provider=AsyncMock(),
        summarizer=summarizer,
        summaries=summaries,
        jobs=jobs,
    )

    await jobs.enqueue(video.video_id, video.url)
    with pytest.raises(RuntimeError, match="LLM failed"):
        await use_case.run(video, video.url, lease_ttl_sec=60)

    assert await summaries.has_transcript(video.video_id)
    assert not await summaries.exists(video.video_id)
    stored = await summaries.get_transcript(video.video_id)
    assert stored is not None
    assert stored.text == transcript.text


@pytest.mark.asyncio
async def test_summarize_skips_fetch_when_transcript_exists(repos: tuple):
    summaries, jobs, _ = repos
    video = _video()
    transcript = _transcript()
    summary = _summary()

    await summaries.save_transcript(video, transcript)

    transcript_provider = AsyncMock()
    transcript_provider.fetch.side_effect = AssertionError("should not fetch")

    summarizer = AsyncMock()
    summarizer.summarize.return_value = summary

    use_case = SummarizeVideo(
        transcript_provider=transcript_provider,
        summarizer=summarizer,
        summaries=summaries,
        jobs=jobs,
    )

    await jobs.enqueue(video.video_id, video.url)
    result = await use_case.run(video, video.url, lease_ttl_sec=60)

    assert result.heading == summary.heading
    transcript_provider.fetch.assert_not_called()
    summarizer.summarize.assert_called_once()


@pytest.mark.asyncio
async def test_failed_job_can_be_requeued(repos: tuple):
    _, jobs, _ = repos
    await jobs.enqueue("abc12345678", "https://youtube.com/watch?v=abc12345678")
    await jobs.claim("abc12345678", lease_ttl_sec=60)
    await jobs.update_status("abc12345678", JobStatus.FAILED, error="boom")

    job = await jobs.enqueue("abc12345678", "https://youtube.com/watch?v=abc12345678")
    assert job.status == JobStatus.PENDING
