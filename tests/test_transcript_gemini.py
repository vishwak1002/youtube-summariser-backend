from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from ytsummariser.adapters.transcript_gemini import (
    CompositeTranscriptAdapter,
    GeminiTranscriptAdapter,
    _extract_response_text,
    _generate_transcript,
)
from ytsummariser.adapters.transcript_ytdlp import YtdlpTranscriptAdapter
from ytsummariser.domain.entities import Transcript, TranscriptSource


def test_extract_response_text_reads_first_candidate():
    payload = {
        "candidates": [
            {"content": {"parts": [{"text": "Hello from Gemini"}]}},
        ]
    }
    assert _extract_response_text(payload) == "Hello from Gemini"


@pytest.mark.asyncio
async def test_generate_transcript_posts_to_gemini_model():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models/gemini-3.1-flash-lite:generateContent")
        assert request.headers["x-goog-api-key"] == "test-key"
        body = json.loads(request.content)
        assert body["contents"][0]["parts"][0]["text"] == "prompt"
        assert body["contents"][0]["parts"][1]["inline_data"]["mime_type"] == "audio/mp4"
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "spoken words here"}]}}]},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        text = await _generate_transcript(
            client,
            api_key="test-key",
            model="gemini-3.1-flash-lite",
            parts=[{"text": "prompt"}, {"inline_data": {"mime_type": "audio/mp4", "data": "abc"}}],
        )
    assert text == "spoken words here"


@pytest.mark.asyncio
async def test_gemini_transcript_fetch_returns_gemini_source(tmp_path):
    audio_path = tmp_path / "audio.m4a"
    audio_path.write_bytes(b"fake-audio")
    adapter = GeminiTranscriptAdapter(api_key="test-key", model="gemini-3.1-flash-lite")

    with patch(
        "ytsummariser.adapters.transcript_gemini._download_audio",
        AsyncMock(return_value=audio_path),
    ), patch.object(
        GeminiTranscriptAdapter,
        "_transcribe_audio",
        AsyncMock(return_value="transcript text"),
    ) as transcribe, patch.object(
        adapter._ytdlp,
        "fetch_metadata",
        AsyncMock(return_value={"duration": 120}),
    ):
        transcript = await adapter.fetch("https://youtu.be/vid123", "vid123")

    assert transcript.text == "transcript text"
    assert transcript.source is TranscriptSource.GEMINI
    transcribe.assert_awaited_once()


@pytest.mark.asyncio
async def test_composite_falls_back_to_gemini_when_subtitles_missing():
    ytdlp = AsyncMock(spec=YtdlpTranscriptAdapter)
    ytdlp.fetch.side_effect = RuntimeError("No subtitles available")
    gemini = AsyncMock(spec=GeminiTranscriptAdapter)
    gemini.fetch.return_value = Transcript(
        video_id="vid123",
        text="gemini transcript",
        source=TranscriptSource.GEMINI,
    )

    composite = CompositeTranscriptAdapter(ytdlp, gemini)
    transcript = await composite.fetch("https://youtu.be/vid123", "vid123")

    assert transcript.source is TranscriptSource.GEMINI
    assert transcript.text == "gemini transcript"
    gemini.fetch.assert_awaited_once_with("https://youtu.be/vid123", "vid123")
