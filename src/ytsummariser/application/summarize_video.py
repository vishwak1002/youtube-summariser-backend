from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from ytsummariser.domain.entities import JobStatus, Summary, Transcript, Video
from ytsummariser.domain.ports import JobRepository, SummarizerProvider, SummaryRepository, TranscriptProvider

if TYPE_CHECKING:
    from ytsummariser.application.index_embeddings import IndexEmbeddings

logger = logging.getLogger(__name__)


class SummarizeVideo:
    def __init__(
        self,
        transcript_provider: TranscriptProvider,
        summarizer: SummarizerProvider,
        summaries: SummaryRepository,
        jobs: JobRepository,
        indexer: IndexEmbeddings | None = None,
    ) -> None:
        self._transcript = transcript_provider
        self._summarizer = summarizer
        self._summaries = summaries
        self._jobs = jobs
        self._indexer = indexer

    async def run(self, video: Video, video_url: str, *, lease_ttl_sec: int) -> Summary:
        claimed = await self._jobs.claim(video.video_id, lease_ttl_sec)
        if not claimed:
            existing = await self._summaries.get_by_video_id(video.video_id)
            if existing:
                return existing
            job = await self._jobs.get(video.video_id)
            if job and job.status == JobStatus.RUNNING:
                raise RuntimeError("Job already in progress")
            raise RuntimeError("Job already in progress")

        try:
            heartbeat = asyncio.create_task(
                self._lease_heartbeat(video.video_id, lease_ttl_sec),
            )
            try:
                await self._jobs.update_status(video.video_id, JobStatus.RUNNING, stage="fetching")
                await self._summaries.save_video(video)

                transcript = await self._summaries.get_transcript(video.video_id)
                if transcript is None:
                    transcript = await self._transcript.fetch(video_url, video.video_id)
                await self._summaries.save_transcript(video, transcript)

                await self._jobs.update_status(video.video_id, JobStatus.RUNNING, stage="summarizing")
                summary = await self._summarizer.summarize(transcript, video)

                await self._summaries.save_summary(video, transcript, summary)
                if self._indexer:
                    await self._jobs.update_status(video.video_id, JobStatus.RUNNING, stage="embedding")
                    try:
                        await self._indexer.index_video(video, transcript)
                    except Exception as exc:
                        logger.warning("Embedding index failed for %s: %s", video.video_id, exc)
                await self._jobs.update_status(video.video_id, JobStatus.COMPLETED, stage="done")
                return summary
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
        except Exception as exc:
            logger.exception("Summarize failed for %s", video.video_id)
            await self._jobs.update_status(
                video.video_id,
                JobStatus.FAILED,
                error=str(exc),
                stage="failed",
            )
            raise

    async def _lease_heartbeat(self, video_id: str, lease_ttl_sec: int) -> None:
        interval = max(lease_ttl_sec // 3, 60)
        while True:
            await asyncio.sleep(interval)
            if not await self._jobs.extend_lease(video_id, lease_ttl_sec):
                break
