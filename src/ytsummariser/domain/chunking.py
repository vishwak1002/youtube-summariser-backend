from __future__ import annotations

from ytsummariser.domain.chunks import TranscriptChunk


def chunk_transcript(
    video_id: str,
    text: str,
    *,
    chunk_size: int = 1500,
    overlap: int = 150,
    duration_sec: int | None = None,
) -> list[TranscriptChunk]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks: list[TranscriptChunk] = []
    start = 0
    idx = 0
    total = len(cleaned)
    while start < total:
        end = min(start + chunk_size, total)
        piece = cleaned[start:end]
        ts = _estimate_timestamp(start, total, duration_sec)
        chunks.append(
            TranscriptChunk(
                video_id=video_id,
                chunk_index=idx,
                text=piece,
                start_char=start,
                timestamp_sec=ts,
            )
        )
        if end >= total:
            break
        start = max(0, end - overlap)
        idx += 1
    return chunks


def _estimate_timestamp(char_pos: int, total_chars: int, duration_sec: int | None) -> int:
    if not duration_sec or total_chars <= 0:
        return 0
    return int((char_pos / total_chars) * duration_sec)
