from __future__ import annotations

import asyncio
import logging
from typing import Any

from ytsummariser.domain.chunks import TranscriptChunk, VectorSearchHit

logger = logging.getLogger(__name__)


class ChromaEmbeddingStore:
    COLLECTION = "transcript_chunks"

    def __init__(self, host: str = "127.0.0.1", port: int = 8000) -> None:
        self._host = host
        self._port = port
        self._collection: Any = None

    def _client(self):
        import chromadb

        return chromadb.HttpClient(host=self._host, port=self._port)

    def _get_collection(self):
        if self._collection is None:
            client = self._client()
            self._collection = client.get_or_create_collection(
                name=self.COLLECTION,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    async def upsert_chunks(self, chunks: list[TranscriptChunk], embeddings: list[list[float]]) -> None:
        await asyncio.to_thread(self._upsert_sync, chunks, embeddings)

    def _upsert_sync(self, chunks: list[TranscriptChunk], embeddings: list[list[float]]) -> None:
        if not chunks:
            return
        col = self._get_collection()
        ids = [f"{c.video_id}_{c.chunk_index}" for c in chunks]
        documents = [c.text for c in chunks]
        metadatas = [
            {
                "video_id": c.video_id,
                "chunk_index": c.chunk_index,
                "timestamp_sec": c.timestamp_sec,
                "start_char": c.start_char,
            }
            for c in chunks
        ]
        col.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)

    async def delete_video(self, video_id: str) -> None:
        await asyncio.to_thread(self._delete_sync, video_id)

    def _delete_sync(self, video_id: str) -> None:
        col = self._get_collection()
        existing = col.get(where={"video_id": video_id})
        if existing and existing.get("ids"):
            col.delete(ids=existing["ids"])

    async def query(
        self,
        embedding: list[float],
        *,
        limit: int = 10,
        video_id: str | None = None,
    ) -> list[VectorSearchHit]:
        return await asyncio.to_thread(self._query_sync, embedding, limit, video_id)

    def _query_sync(
        self,
        embedding: list[float],
        limit: int,
        video_id: str | None,
    ) -> list[VectorSearchHit]:
        col = self._get_collection()
        where = {"video_id": video_id} if video_id else None
        result = col.query(
            query_embeddings=[embedding],
            n_results=limit,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        hits: list[VectorSearchHit] = []
        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]
        for _id, doc, meta, dist in zip(ids, docs, metas, dists, strict=False):
            if not meta:
                continue
            score = 1.0 - float(dist) if dist is not None else 0.0
            hits.append(
                VectorSearchHit(
                    video_id=str(meta.get("video_id", "")),
                    chunk_index=int(meta.get("chunk_index", 0)),
                    text=doc or "",
                    timestamp_sec=int(meta.get("timestamp_sec", 0)),
                    score=score,
                )
            )
        return hits

    async def health_check(self) -> bool:
        try:
            await asyncio.to_thread(self._get_collection)
            return True
        except Exception as exc:
            logger.debug("Chroma health check failed: %s", exc)
            return False


class NullEmbeddingStore:
    async def upsert_chunks(self, chunks: list[TranscriptChunk], embeddings: list[list[float]]) -> None:
        return None

    async def delete_video(self, video_id: str) -> None:
        return None

    async def query(
        self,
        embedding: list[float],
        *,
        limit: int = 10,
        video_id: str | None = None,
    ) -> list[VectorSearchHit]:
        return []

    async def health_check(self) -> bool:
        return False
