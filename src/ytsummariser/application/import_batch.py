from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ytsummariser.adapters.batch_sqlite import BatchItemRecord, BatchRecord, SqliteBatchRepository
from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.domain.entities import JobStatus
from ytsummariser.domain.url_import import parse_url_file

if TYPE_CHECKING:
    from ytsummariser.adapters.embedding_chromadb import ChromaEmbeddingStore, NullEmbeddingStore


@dataclass(frozen=True)
class ImportBatchResult:
    batch: BatchRecord
    duplicate_in_file_count: int
    invalid_lines: list[dict]
    items: list[dict]


@dataclass(frozen=True)
class _PlannedUrl:
    video_id: str
    url: str
    disposition: str
    detail: str | None
    job_status: str | None


class ImportBatch:
    def __init__(
        self,
        batches: SqliteBatchRepository,
        jobs: SqliteJobRepository,
        summaries: SqliteSummaryRepository,
        *,
        embedding_store: ChromaEmbeddingStore | NullEmbeddingStore | None = None,
    ) -> None:
        self._batches = batches
        self._jobs = jobs
        self._summaries = summaries
        self._embedding_store = embedding_store

    def bind_embedding_store(self, store: ChromaEmbeddingStore | NullEmbeddingStore) -> None:
        self._embedding_store = store

    async def run(
        self,
        content: str,
        *,
        source_filename: str | None = None,
        force: bool = False,
    ) -> ImportBatchResult:
        parsed_lines = parse_url_file(content)
        total_lines = len(content.splitlines())

        if not parsed_lines:
            raise ValueError("No URLs found in file")

        valid_lines = [
            line
            for line in parsed_lines
            if line.disposition != "invalid" and line.disposition != "duplicate_in_file"
        ]
        if not valid_lines and all(line.disposition == "invalid" for line in parsed_lines):
            raise ValueError("No valid URLs found in file")

        batch_id = str(uuid.uuid4())
        batch_items: list[BatchItemRecord] = []
        response_items: list[dict] = []
        invalid_lines: list[dict] = []
        planned_enqueues: list[_PlannedUrl] = []

        enqueued = 0
        skipped = 0
        invalid = 0
        duplicate_in_file = 0

        for line in parsed_lines:
            if line.disposition == "invalid":
                invalid += 1
                invalid_lines.append(
                    {"line": line.line_number, "raw": line.raw_line, "error": line.error or "Invalid URL"}
                )
                batch_items.append(
                    BatchItemRecord(
                        batch_id=batch_id,
                        line_number=line.line_number,
                        video_id=None,
                        disposition="invalid",
                        detail=line.error,
                    )
                )
                continue

            if line.disposition == "duplicate_in_file":
                duplicate_in_file += 1
                batch_items.append(
                    BatchItemRecord(
                        batch_id=batch_id,
                        line_number=line.line_number,
                        video_id=line.video_id,
                        disposition="duplicate_in_file",
                        detail=line.error,
                    )
                )
                continue

            assert line.video_id is not None
            url = line.url or f"https://www.youtube.com/watch?v={line.video_id}"
            disposition, detail, job_status = await self._plan_url(line.video_id, force=force)

            if disposition == "enqueued":
                enqueued += 1
                planned_enqueues.append(
                    _PlannedUrl(
                        video_id=line.video_id,
                        url=url,
                        disposition=disposition,
                        detail=detail,
                        job_status=job_status,
                    )
                )
            else:
                skipped += 1

            batch_items.append(
                BatchItemRecord(
                    batch_id=batch_id,
                    line_number=line.line_number,
                    video_id=line.video_id,
                    disposition=disposition,
                    detail=detail,
                )
            )
            item: dict = {
                "line": line.line_number,
                "video_id": line.video_id,
                "disposition": disposition,
            }
            if job_status:
                item["job_status"] = job_status
            if detail:
                item["detail"] = detail
            response_items.append(item)

        valid_count = enqueued + skipped
        batch = await self._batches.create_with_items(
            batch_id,
            source_filename=source_filename,
            force=force,
            total_lines=total_lines,
            valid_count=valid_count,
            enqueued_count=enqueued,
            skipped_count=skipped,
            invalid_count=invalid,
            items=batch_items,
        )

        for planned in planned_enqueues:
            await self._enqueue_url(planned.video_id, planned.url, force=force)

        return ImportBatchResult(
            batch=batch,
            duplicate_in_file_count=duplicate_in_file,
            invalid_lines=invalid_lines,
            items=response_items,
        )

    async def _plan_url(
        self,
        video_id: str,
        *,
        force: bool,
    ) -> tuple[str, str | None, str | None]:
        job = await self._jobs.get(video_id)

        if force:
            if job and job.status == JobStatus.RUNNING:
                return "skipped", "in_progress", job.status
            return "enqueued", None, JobStatus.PENDING

        if await self._summaries.exists(video_id):
            return "skipped", "already_summarized", JobStatus.COMPLETED

        if job and job.status in (JobStatus.PENDING, JobStatus.RUNNING):
            return "skipped", "in_progress", job.status

        if job and job.status == JobStatus.FAILED:
            return "enqueued", None, JobStatus.PENDING

        if job and job.status == JobStatus.COMPLETED:
            return "skipped", "already_summarized", JobStatus.COMPLETED

        return "enqueued", None, JobStatus.PENDING

    async def _enqueue_url(self, video_id: str, url: str, *, force: bool) -> None:
        if force:
            job = await self._jobs.get(video_id)
            if job and job.status == JobStatus.RUNNING:
                return
            if await self._summaries.exists(video_id):
                await self._summaries.delete(video_id)
                await self._delete_embeddings(video_id)
            await self._jobs.reset_to_pending(video_id, url)
            return

        if await self._summaries.exists(video_id):
            return

        job = await self._jobs.get(video_id)
        if job and job.status in (JobStatus.PENDING, JobStatus.RUNNING):
            return

        await self._jobs.enqueue(video_id, url)

    async def _delete_embeddings(self, video_id: str) -> None:
        if self._embedding_store is None:
            return
        try:
            await self._embedding_store.delete_video(video_id)
        except Exception:
            pass

    async def get_status(self, batch_id: str) -> dict | None:
        batch = await self._batches.get(batch_id)
        if not batch:
            return None

        items = await self._batches.list_items(batch_id)
        progress = {"total": 0, "completed": 0, "failed": 0, "pending": 0}
        response_items: list[dict] = []

        for item in items:
            entry: dict = {
                "line": item.line_number,
                "video_id": item.video_id,
                "disposition": item.disposition,
            }
            if item.detail:
                entry["detail"] = item.detail

            if item.disposition != "enqueued" or not item.video_id:
                response_items.append(entry)
                continue

            progress["total"] += 1
            job = await self._jobs.get(item.video_id)
            if not job:
                if await self._summaries.exists(item.video_id):
                    progress["completed"] += 1
                    entry["job_status"] = JobStatus.COMPLETED
                else:
                    progress["failed"] += 1
                    entry["job_status"] = JobStatus.FAILED
                    entry["error"] = "Job lost (removed on restart)"
            elif job.status == JobStatus.COMPLETED:
                progress["completed"] += 1
                entry["job_status"] = job.status
            elif job.status == JobStatus.FAILED:
                progress["failed"] += 1
                entry["job_status"] = job.status
                if job.error:
                    entry["error"] = job.error
            else:
                progress["pending"] += 1
                entry["job_status"] = job.status
                if job.stage:
                    entry["stage"] = job.stage

            response_items.append(entry)

        status = batch.status
        if progress["total"] > 0 and progress["pending"] == 0:
            status = "completed"
            if batch.status != "completed":
                await self._batches.set_status(batch_id, "completed")

        return {
            "batch_id": batch.batch_id,
            "status": status,
            "progress": progress,
            "items": response_items,
        }
