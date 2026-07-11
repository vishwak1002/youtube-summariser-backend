from __future__ import annotations

import sqlite3

import pytest

from ytsummariser.adapters.batch_sqlite import SqliteBatchRepository
from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.application.import_batch import ImportBatch
from ytsummariser.domain.entities import JobStatus, Summary, SummaryBullet, Transcript, TranscriptSource, Video

VID1 = "dQw4w9WgXcQ"
VID2 = "abc12345678"
URL1 = f"https://www.youtube.com/watch?v={VID1}"
URL2 = f"https://www.youtube.com/watch?v={VID2}"


@pytest.fixture
def import_batch() -> tuple[ImportBatch, SqliteJobRepository, SqliteSummaryRepository]:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    batches = SqliteBatchRepository(conn)
    jobs = SqliteJobRepository(conn)
    summaries = SqliteSummaryRepository(conn)
    return ImportBatch(batches, jobs, summaries), jobs, summaries


def _seed_summary(summaries: SqliteSummaryRepository, video_id: str) -> None:
    video = Video(
        video_id=video_id,
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url=f"https://youtube.com/watch?v={video_id}",
    )
    transcript = Transcript(video_id=video_id, text="hello", source=TranscriptSource.SUBTITLE)
    summary = Summary(
        video_id=video_id,
        heading="Heading",
        summary="Summary text",
        bullets=tuple(SummaryBullet(text=f"p{i}", timestamp_sec=i * 10) for i in range(5)),
        model_id="test",
    )
    summaries._save_sync(video, transcript, summary)  # noqa: SLF001


@pytest.mark.asyncio
async def test_import_enqueues_new_urls(import_batch: tuple):
    use_case, jobs, _ = import_batch
    content = f"{URL1}\n{URL2}\n"
    result = await use_case.run(content, source_filename="urls.txt")

    assert result.batch.enqueued_count == 2
    assert result.batch.skipped_count == 0
    assert await jobs.get(VID1) is not None
    assert await jobs.get(VID2) is not None


@pytest.mark.asyncio
async def test_import_skips_existing_summary(import_batch: tuple):
    use_case, jobs, summaries = import_batch
    _seed_summary(summaries, VID1)

    result = await use_case.run(f"{URL1}\n{URL2}\n")
    assert result.batch.enqueued_count == 1
    assert result.batch.skipped_count == 1
    skipped = next(item for item in result.items if item["video_id"] == VID1)
    assert skipped["disposition"] == "skipped"
    assert skipped["detail"] == "already_summarized"
    assert await jobs.get(VID2) is not None


@pytest.mark.asyncio
async def test_import_skips_in_progress_job(import_batch: tuple):
    use_case, jobs, _ = import_batch
    await jobs.enqueue(VID1, URL1)
    await jobs.update_status(VID1, JobStatus.RUNNING, stage="fetching")

    result = await use_case.run(f"{URL1}\n")
    assert result.batch.enqueued_count == 0
    assert result.batch.skipped_count == 1
    assert result.items[0]["detail"] == "in_progress"


@pytest.mark.asyncio
async def test_import_force_re_enqueues_existing_summary(import_batch: tuple):
    use_case, jobs, summaries = import_batch
    _seed_summary(summaries, VID1)

    result = await use_case.run(f"{URL1}\n", force=True)
    assert result.batch.enqueued_count == 1
    assert not await summaries.exists(VID1)
    job = await jobs.get(VID1)
    assert job is not None
    assert job.status == JobStatus.PENDING


@pytest.mark.asyncio
async def test_import_force_skips_running_job(import_batch: tuple):
    use_case, jobs, _ = import_batch
    await jobs.enqueue(VID1, URL1)
    await jobs.update_status(VID1, JobStatus.RUNNING, stage="fetching")

    result = await use_case.run(f"{URL1}\n", force=True)
    assert result.batch.enqueued_count == 0
    assert result.batch.skipped_count == 1
    assert result.items[0]["detail"] == "in_progress"
    job = await jobs.get(VID1)
    assert job is not None
    assert job.status == JobStatus.RUNNING


@pytest.mark.asyncio
async def test_batch_status_treats_pruned_job_as_failed(import_batch: tuple):
    use_case, jobs, _ = import_batch
    result = await use_case.run(f"{URL1}\n")
    jobs._prune_orphans_sync()  # noqa: SLF001

    status = await use_case.get_status(result.batch.batch_id)
    assert status is not None
    assert status["status"] == "completed"
    assert status["progress"]["failed"] == 1
    assert status["progress"]["pending"] == 0


@pytest.mark.asyncio
async def test_batch_status_marks_completed_when_jobs_terminal(import_batch: tuple):
    use_case, jobs, _ = import_batch
    result = await use_case.run(f"{URL1}\n")
    await jobs.update_status(VID1, JobStatus.COMPLETED)

    status = await use_case.get_status(result.batch.batch_id)
    assert status is not None
    assert status["status"] == "completed"
    assert status["progress"]["completed"] == 1
    assert status["progress"]["pending"] == 0
