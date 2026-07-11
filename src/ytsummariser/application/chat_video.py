from __future__ import annotations

import logging
from dataclasses import dataclass

from ytsummariser.domain.chunking import chunk_transcript
from ytsummariser.domain.ports import EmbeddingProvider, EmbeddingStore, SummarizerProvider, SummaryRepository

logger = logging.getLogger(__name__)

_CHAT_SYSTEM = """You answer questions about a YouTube video using ONLY the provided transcript excerpts.
Cite sources using [MM:SS] timestamps from the excerpt metadata.
If the answer is not in the excerpts, say you don't know.
Keep answers concise (2-4 sentences)."""


@dataclass(frozen=True)
class ChatCitation:
    timestamp_sec: int
    excerpt: str


@dataclass(frozen=True)
class ChatResult:
    answer: str
    citations: list[ChatCitation]


class ChatVideo:
    def __init__(
        self,
        summaries: SummaryRepository,
        embedder: EmbeddingProvider,
        store: EmbeddingStore,
        summarizer: SummarizerProvider,
    ) -> None:
        self._summaries = summaries
        self._embedder = embedder
        self._store = store
        self._summarizer = summarizer

    async def ask(self, video_id: str, question: str) -> ChatResult:
        detail = await self._summaries.get_detail(video_id)
        if not detail:
            raise ValueError("Video summary not found")

        store_ok = await self._store.health_check()
        embed_ok = await self._embedder.health_check()
        if store_ok and embed_ok:
            return await self._ask_semantic(video_id, question, detail)
        return await self._ask_keyword(video_id, question, detail)

    async def _ask_semantic(self, video_id: str, question: str, detail: dict) -> ChatResult:
        query_vec = (await self._embedder.embed([question]))[0]
        hits = await self._store.query(query_vec, limit=5, video_id=video_id)
        if not hits:
            return await self._ask_keyword(video_id, question, detail)

        context_blocks = []
        citations: list[ChatCitation] = []
        for h in hits:
            ts = _format_ts(h.timestamp_sec)
            context_blocks.append(f"[{ts}] {h.text}")
            citations.append(ChatCitation(timestamp_sec=h.timestamp_sec, excerpt=h.text[:200]))

        user_msg = _build_user_message(detail, context_blocks, question)
        answer = await self._summarizer.complete(_CHAT_SYSTEM, user_msg)
        return ChatResult(answer=answer, citations=citations)

    async def _ask_keyword(self, video_id: str, question: str, detail: dict) -> ChatResult:
        transcript = await self._summaries.get_transcript(video_id)
        if not transcript or not transcript.text.strip():
            raise RuntimeError("Transcript not available for chat")

        video = await self._summaries.get_video(video_id)
        duration = video.duration_sec if video else None
        chunks = chunk_transcript(video_id, transcript.text, duration_sec=duration)
        if not chunks:
            raise RuntimeError("No transcript chunks available for chat")

        terms = {w.lower() for w in question.split() if len(w) > 2}
        scored: list[tuple[int, object]] = []
        for chunk in chunks:
            words = set(chunk.text.lower().split())
            score = len(terms & words) if terms else 0
            scored.append((score, chunk))
        scored.sort(key=lambda item: (-item[0], item[1].chunk_index))
        top = [c for s, c in scored if s > 0][:5] or [c for _, c in scored[:5]]

        context_blocks = []
        citations: list[ChatCitation] = []
        for chunk in top:
            ts = _format_ts(chunk.timestamp_sec)
            context_blocks.append(f"[{ts}] {chunk.text}")
            citations.append(ChatCitation(timestamp_sec=chunk.timestamp_sec, excerpt=chunk.text[:200]))

        user_msg = _build_user_message(detail, context_blocks, question)
        answer = await self._summarizer.complete(_CHAT_SYSTEM, user_msg)
        return ChatResult(answer=answer, citations=citations)


def _build_user_message(detail: dict, context_blocks: list[str], question: str) -> str:
    title = detail.get("title", "video")
    return f"""Video: {title}

Transcript excerpts:
{chr(10).join(context_blocks)}

Question: {question}"""


def _format_ts(seconds: int) -> str:
    m, s = divmod(max(0, seconds), 60)
    return f"{m}:{s:02d}"
