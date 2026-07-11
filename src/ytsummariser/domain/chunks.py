from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TranscriptChunk:
    video_id: str
    chunk_index: int
    text: str
    start_char: int
    timestamp_sec: int


@dataclass(frozen=True)
class VectorSearchHit:
    video_id: str
    chunk_index: int
    text: str
    timestamp_sec: int
    score: float
