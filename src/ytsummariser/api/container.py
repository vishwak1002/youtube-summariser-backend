from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ytsummariser.adapters.batch_sqlite import SqliteBatchRepository
from ytsummariser.adapters.channel_rss import RssChannelMonitor
from ytsummariser.adapters.channel_sqlite import SqliteChannelRepository
from ytsummariser.adapters.chromadb_lifecycle import ChromaDBLifecycle
from ytsummariser.adapters.embedding_chromadb import ChromaEmbeddingStore, NullEmbeddingStore
from ytsummariser.adapters.embedding_openai_compat import (
    OpenAICompatEmbeddingProvider,
    provider_offers_embeddings,
)
from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.null_embedding import NullEmbeddingProvider
from ytsummariser.adapters.summarizer_openai_compat import OpenAICompatSummarizer
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.adapters.db_connection import DbConnection, LibsqlConnection
from ytsummariser.adapters.sqlite_db import connect, init_schema
from ytsummariser.adapters.transcript_gemini import CompositeTranscriptAdapter, GeminiTranscriptAdapter
from ytsummariser.adapters.transcript_ytdlp import YtdlpTranscriptAdapter
from ytsummariser.application.chat_video import ChatVideo
from ytsummariser.application.hybrid_search import HybridSearch
from ytsummariser.application.import_batch import ImportBatch
from ytsummariser.application.index_embeddings import IndexEmbeddings
from ytsummariser.application.poll_channels import PollChannels
from ytsummariser.application.summarize_video import SummarizeVideo
from ytsummariser.config import Settings
from ytsummariser.domain.entities import JobStatus
from ytsummariser.domain.ports import EmbeddingProvider
from ytsummariser.domain.youtube import published_at_from_ytdlp_meta

logger = logging.getLogger(__name__)


@dataclass
class AppContainer:
    settings: Settings
    conn: DbConnection
    jobs: SqliteJobRepository
    batches: SqliteBatchRepository
    summaries: SqliteSummaryRepository
    channels: SqliteChannelRepository
    transcript: CompositeTranscriptAdapter
    summarizer: OpenAICompatSummarizer
    embedder: EmbeddingProvider
    embedding_store: ChromaEmbeddingStore | NullEmbeddingStore
    chroma_lifecycle: ChromaDBLifecycle | None
    summarize_use_case: SummarizeVideo
    import_batch: ImportBatch
    hybrid_search: HybridSearch
    chat_video: ChatVideo
    channel_monitor: RssChannelMonitor
    poll_channels: PollChannels
    semantic_search_enabled: bool = False
    _worker_task: asyncio.Task | None = None
    _channel_poll_task: asyncio.Task | None = None
    _in_flight: set[str] | None = None
    _job_semaphore: asyncio.Semaphore | None = None
    _last_reconcile_at: datetime = field(default_factory=datetime.utcnow)

    @classmethod
    def create(cls, settings: Settings | None = None) -> AppContainer:
        settings = settings or Settings.from_yaml()
        conn = connect(settings)
        init_schema(conn)
        jobs = SqliteJobRepository(conn)
        batches = SqliteBatchRepository(conn)
        summaries = SqliteSummaryRepository(conn)
        pruned_jobs = jobs._prune_orphans_sync()  # noqa: SLF001
        pruned_fts = summaries._prune_orphan_fts_sync()  # noqa: SLF001
        if pruned_jobs or pruned_fts:
            logger.info("Pruned stale rows: jobs=%s fts=%s", pruned_jobs, pruned_fts)
        channels = SqliteChannelRepository(conn)
        api_key = settings.resolved_api_key()
        base_url = settings.resolved_base_url()
        ytdlp = YtdlpTranscriptAdapter(max_duration_sec=settings.max_duration_sec)
        gemini_transcript = GeminiTranscriptAdapter(
            api_key=api_key,
            model=settings.resolved_chat_model(),
            max_duration_sec=settings.max_duration_sec,
            ssl_verify=settings.ssl_verify,
            ca_bundle_path=settings.ca_bundle_path,
        )
        transcript = CompositeTranscriptAdapter(ytdlp, gemini_transcript)
        summarizer = OpenAICompatSummarizer(
            base_url=base_url,
            model=settings.resolved_chat_model(),
            api_key=api_key,
            max_retries=settings.summarizer_max_retries,
            timeout_sec=settings.summarizer_timeout_sec,
            system_prompt=settings.summarizer_system_prompt,
            user_template=settings.summarizer_user_template,
            retry_suffix=settings.summarizer_retry_suffix,
            max_chars_per_chunk=settings.summarizer_max_chars_per_chunk,
            map_reduce_threshold_chars=settings.summarizer_map_reduce_threshold_chars,
            ssl_verify=settings.ssl_verify,
            ca_bundle_path=settings.ca_bundle_path,
        )
        embedder: EmbeddingProvider = NullEmbeddingProvider()
        if settings.embeddings_enabled:
            embedder = OpenAICompatEmbeddingProvider(
                base_url=base_url,
                model=settings.resolved_embedding_model(),
                api_key=api_key,
                ssl_verify=settings.ssl_verify,
                ca_bundle_path=settings.ca_bundle_path,
            )
        chroma_lifecycle = ChromaDBLifecycle(
            data_path=settings.chroma_path,
            host=settings.chroma_host,
            port=settings.chroma_port,
        )
        embedding_store: ChromaEmbeddingStore | NullEmbeddingStore = NullEmbeddingStore()
        semantic_enabled = False

        indexer = IndexEmbeddings(summaries, embedder, embedding_store)
        summarize_use_case = SummarizeVideo(transcript, summarizer, summaries, jobs, indexer=indexer)
        import_batch = ImportBatch(batches, jobs, summaries, embedding_store=embedding_store)
        hybrid_search = HybridSearch(summaries, embedder, embedding_store)
        chat_video = ChatVideo(summaries, embedder, embedding_store, summarizer)
        channel_monitor = RssChannelMonitor()
        poll_channels = PollChannels(channels, jobs, summaries, channel_monitor)

        container = cls(
            settings=settings,
            conn=conn,
            jobs=jobs,
            batches=batches,
            summaries=summaries,
            channels=channels,
            transcript=transcript,
            summarizer=summarizer,
            embedder=embedder,
            embedding_store=embedding_store,
            chroma_lifecycle=chroma_lifecycle,
            summarize_use_case=summarize_use_case,
            import_batch=import_batch,
            hybrid_search=hybrid_search,
            chat_video=chat_video,
            channel_monitor=channel_monitor,
            poll_channels=poll_channels,
            semantic_search_enabled=semantic_enabled,
        )
        return container

    async def start_services(self) -> None:
        mode = self.settings.run_mode
        await self._start_shared_services()
        if mode in ("all", "worker"):
            await self.start_worker()
            asyncio.create_task(self._backfill_published_dates())
        if mode == "worker":
            logger.info("Running in worker mode — HTTP API disabled on this process")
        elif mode == "api":
            logger.info(
                "Running in API-only mode — start a separate worker for job processing "
                "and channel polling (ytsummariser-worker)"
            )

    async def _start_shared_services(self) -> None:
        api_key = self.settings.resolved_api_key()
        if self.settings.embeddings_enabled and api_key:
            offers = await provider_offers_embeddings(
                base_url=self.settings.resolved_base_url(),
                api_key=api_key,
                model=self.settings.resolved_embedding_model(),
                ssl_verify=self.settings.ssl_verify,
                ca_bundle_path=self.settings.ca_bundle_path,
            )
            if not offers:
                logger.warning(
                    "Gemini does not expose embedding models on this account — "
                    "semantic search and vector chat disabled (FTS + keyword chat still work)"
                )
                self.embedder = NullEmbeddingProvider()
        if self.chroma_lifecycle:
            started = await self.chroma_lifecycle.start()
            if started:
                self.embedding_store = ChromaEmbeddingStore(
                    host=self.settings.chroma_host,
                    port=self.settings.chroma_port,
                )
                chroma_ok = await self.embedding_store.health_check()
                embed_ok = await self.embedder.health_check()
                self.semantic_search_enabled = chroma_ok and embed_ok
        indexer = IndexEmbeddings(self.summaries, self.embedder, self.embedding_store)
        self.summarize_use_case = SummarizeVideo(
            self.transcript,
            self.summarizer,
            self.summaries,
            self.jobs,
            indexer=indexer,
        )
        self.hybrid_search = HybridSearch(self.summaries, self.embedder, self.embedding_store)
        self.chat_video = ChatVideo(
            self.summaries, self.embedder, self.embedding_store, self.summarizer
        )
        self.poll_channels = PollChannels(
            self.channels, self.jobs, self.summaries, self.channel_monitor
        )
        self.import_batch.bind_embedding_store(self.embedding_store)
        if not self.settings.resolved_api_key():
            logger.warning("GEMINI_API_KEY is not set — summarization and embeddings will fail")

    async def backfill_published_dates(self, *, batch_size: int = 50) -> dict[str, int]:
        """Fetch yt-dlp metadata for existing videos missing published_at."""
        updated = 0
        skipped = 0
        failed = 0
        while True:
            missing = await self.summaries.list_videos_missing_published_at(limit=batch_size)
            if not missing:
                break
            batch_updated = 0
            for video_id, url in missing:
                try:
                    meta = await self.transcript.fetch_metadata(url)
                    published = published_at_from_ytdlp_meta(meta)
                    if published is None:
                        skipped += 1
                        continue
                    await self.summaries.patch_published_at(video_id, published)
                    updated += 1
                    batch_updated += 1
                except Exception:
                    failed += 1
                    logger.warning("Could not backfill published_at for %s", video_id, exc_info=True)
            if batch_updated == 0:
                break
        remaining = await self.summaries.count_videos_missing_published_at()
        if updated:
            logger.info("Backfilled published_at for %s video(s)", updated)
        return {
            "updated": updated,
            "skipped": skipped,
            "failed": failed,
            "remaining": remaining,
        }

    async def _backfill_published_dates(self) -> None:
        await self.backfill_published_dates()

    async def stop_services(self) -> None:
        await self.stop_worker()
        if self.chroma_lifecycle:
            await self.chroma_lifecycle.stop()

    async def start_worker(self) -> None:
        if self._in_flight is None:
            self._in_flight = set()
        if self._job_semaphore is None:
            self._job_semaphore = asyncio.Semaphore(self.settings.job_concurrency)
        reclaimed = await self.jobs.reclaim_stale()
        if reclaimed:
            logger.info("Reclaimed %s stale jobs", reclaimed)
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker_loop())
        if self._channel_poll_task is None or self._channel_poll_task.done():
            self._channel_poll_task = asyncio.create_task(self._channel_poll_loop())

    async def stop_worker(self) -> None:
        for task in (self._worker_task, self._channel_poll_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._worker_task = None
        self._channel_poll_task = None

    async def _worker_loop(self) -> None:
        assert self._in_flight is not None
        assert self._job_semaphore is not None
        while True:
            try:
                reclaimed = await self.jobs.reclaim_stale()
                if reclaimed:
                    logger.info("Reclaimed %s stale jobs", reclaimed)
                pending = await self.jobs.list_pending(limit=self.settings.job_concurrency * 3)
                for video_id, url in pending:
                    if video_id in self._in_flight:
                        continue
                    self._in_flight.add(video_id)
                    asyncio.create_task(self._process_job(video_id, url))
            except Exception:
                logger.exception("Worker loop error")
            await asyncio.sleep(self.settings.job_poll_interval_sec)

    async def _channel_poll_loop(self) -> None:
        interval_sec = self.settings.channel_poll_interval_min * 60
        reconcile_hours = self.settings.channel_reconcile_interval_hours
        while True:
            try:
                enqueued = await self.poll_channels.poll_all(reconcile=False)
                if enqueued:
                    logger.info("Channel poll enqueued %s video(s)", enqueued)

                now = datetime.utcnow()
                if now - self._last_reconcile_at >= timedelta(hours=reconcile_hours):
                    reconciled = await self.poll_channels.poll_all(reconcile=True)
                    self._last_reconcile_at = now
                    if reconciled:
                        logger.info("Channel reconcile enqueued %s video(s)", reconciled)
            except Exception:
                logger.exception("Channel poll loop error")
            await asyncio.sleep(interval_sec)

    async def _process_job(self, video_id: str, url: str) -> None:
        assert self._in_flight is not None
        assert self._job_semaphore is not None
        try:
            async with self._job_semaphore:
                if not url:
                    url = f"https://www.youtube.com/watch?v={video_id}"
                try:
                    video = await self.transcript.video_from_url(url)
                except Exception as exc:
                    await self.jobs.update_status(
                        video_id,
                        JobStatus.FAILED,
                        error=f"Metadata fetch failed: {exc}",
                    )
                    return
                try:
                    await self.summarize_use_case.run(
                        video,
                        url,
                        lease_ttl_sec=self.settings.job_lease_ttl_sec,
                    )
                except RuntimeError:
                    pass
                except Exception as exc:
                    logger.exception("Worker failed for %s", video_id)
                    await self.jobs.update_status(video_id, JobStatus.FAILED, error=str(exc))
        finally:
            self._in_flight.discard(video_id)
