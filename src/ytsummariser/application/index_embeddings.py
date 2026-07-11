from __future__ import annotations

import logging
from datetime import datetime

from ytsummariser.domain.chunking import chunk_transcript
from ytsummariser.domain.entities import Transcript, Video
from ytsummariser.domain.ports import EmbeddingProvider, EmbeddingStore, SummaryRepository

logger = logging.getLogger(__name__)


class IndexEmbeddings:
    def __init__(
        self,
        summaries: SummaryRepository,
        embedder: EmbeddingProvider,
        store: EmbeddingStore,
    ) -> None:
        self._summaries = summaries
        self._embedder = embedder
        self._store = store

    async def index_video(self, video: Video, transcript: Transcript) -> bool:
        if not await self._embedder.health_check():
            logger.warning("Embedder unavailable — skipping index for %s", video.video_id)
            return False
        if not await self._store.health_check():
            logger.warning("Vector store unavailable — skipping index for %s", video.video_id)
            return False
        chunks = chunk_transcript(
            video.video_id,
            transcript.text,
            duration_sec=video.duration_sec,
        )
        if not chunks:
            return True
        texts = [c.text for c in chunks]
        embeddings = await self._embedder.embed(texts)
        await self._store.delete_video(video.video_id)
        await self._store.upsert_chunks(chunks, embeddings)
        return True
