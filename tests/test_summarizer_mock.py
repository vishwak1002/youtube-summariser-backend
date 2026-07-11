from __future__ import annotations

import json

import pytest

from ytsummariser.adapters.summarizer_openai_compat import OpenAICompatSummarizer
from ytsummariser.domain.entities import SummaryBullet, Transcript, TranscriptSource, Video


class _FakeCompletions:
    def __init__(self, payload: dict):
        self._payload = payload
        self.last_user_content = ""
        self.last_system_content = ""

    async def create(self, **kwargs):
        messages = kwargs.get("messages", [])
        for msg in messages:
            if msg.get("role") == "user":
                self.last_user_content = msg.get("content", "")
            if msg.get("role") == "system":
                self.last_system_content = msg.get("content", "")
        class Msg:
            content = json.dumps(self._payload)

        class Choice:
            message = Msg()

        class Resp:
            choices = [Choice()]

        return Resp()


class _FakeClient:
    def __init__(self, payload: dict):
        self.chat = type("Chat", (), {"completions": _FakeCompletions(payload)})()
        self.completions = self.chat.completions


@pytest.mark.asyncio
async def test_summarizer_parses_valid_json(monkeypatch):
    payload = {
        "heading": "Test heading",
        "summary": "Detailed summary paragraph.",
        "bullets": [{"text": f"Bullet {i}", "timestamp_sec": i * 60} for i in range(1, 6)],
    }
    summarizer = OpenAICompatSummarizer(base_url="http://test", model="test", api_key="x")
    summarizer._client = _FakeClient(payload)  # noqa: SLF001

    video = Video(
        video_id="abc12345678",
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url="https://youtube.com/watch?v=abc12345678",
    )
    transcript = Transcript(
        video_id="abc12345678",
        text="Hello world transcript",
        source=TranscriptSource.SUBTITLE,
    )
    summary = await summarizer.summarize(transcript, video)
    assert summary.heading == payload["heading"]
    assert summary.summary == payload["summary"]
    assert len(summary.bullets) == 5
    assert summary.bullets[0].timestamp_sec == 60


@pytest.mark.asyncio
async def test_summarizer_uses_map_reduce_for_long_transcript():
    chunk_payload = {
        "segment_summary": "Segment overview.",
        "points": [{"text": "Chunk point", "timestamp_sec": 30}],
    }
    final_payload = {
        "heading": "Test heading",
        "summary": "Detailed summary paragraph.",
        "bullets": [{"text": f"Bullet {i}", "timestamp_sec": i * 60} for i in range(1, 6)],
    }

    class _MapReduceCompletions:
        def __init__(self) -> None:
            self.calls = 0
            self.last_user_content = ""

        async def create(self, **kwargs):
            self.calls += 1
            messages = kwargs.get("messages", [])
            user = next(m["content"] for m in messages if m.get("role") == "user")
            self.last_user_content = user
            payload = final_payload if "Partial segment summaries" in user else chunk_payload

            class Msg:
                content = json.dumps(payload)

            class Choice:
                message = Msg()

            class Resp:
                choices = [Choice()]

            return Resp()

    summarizer = OpenAICompatSummarizer(
        base_url="http://test",
        model="test",
        api_key="x",
        map_reduce_threshold_chars=1000,
        max_chars_per_chunk=500,
    )
    fake = _MapReduceCompletions()
    summarizer._client = type("C", (), {"chat": type("Chat", (), {"completions": fake})()})()  # noqa: SLF001

    long_text = "word " * 5_000
    video = Video(
        video_id="abc12345678",
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url="https://youtube.com/watch?v=abc12345678",
        duration_sec=600,
    )
    transcript = Transcript(
        video_id="abc12345678",
        text=long_text,
        source=TranscriptSource.SUBTITLE,
    )
    summary = await summarizer.summarize(transcript, video)
    assert summary.heading == final_payload["heading"]
    assert fake.calls > 1
    assert long_text not in fake.last_user_content


@pytest.mark.asyncio
async def test_summarizer_uses_configured_prompts():
    payload = {
        "heading": "Test heading",
        "summary": "Detailed summary paragraph.",
        "bullets": [{"text": f"Bullet {i}", "timestamp_sec": i * 60} for i in range(1, 6)],
    }
    summarizer = OpenAICompatSummarizer(
        base_url="http://test",
        model="test",
        api_key="x",
        system_prompt="Custom system prompt",
        user_template="Title: {title}\nChannel: {channel_name}\nBody: {transcript}",
        retry_suffix="Try again.",
    )
    fake_client = _FakeClient(payload)
    summarizer._client = fake_client  # noqa: SLF001

    video = Video(
        video_id="abc12345678",
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url="https://youtube.com/watch?v=abc12345678",
    )
    transcript = Transcript(
        video_id="abc12345678",
        text="Hello world transcript",
        source=TranscriptSource.SUBTITLE,
    )
    await summarizer.summarize(transcript, video)
    assert fake_client.completions.last_system_content == "Custom system prompt"
    assert fake_client.completions.last_user_content == "Title: Test\nChannel: Channel\nBody: Hello world transcript"


def test_summarizer_rejects_invalid_user_template():
    with pytest.raises(ValueError, match="user_template must include placeholders"):
        OpenAICompatSummarizer(
            base_url="http://test",
            model="test",
            api_key="x",
            user_template="Missing placeholders",
        )


@pytest.mark.asyncio
async def test_summarizer_waits_one_minute_on_rate_limit(monkeypatch):
    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "ytsummariser.adapters.summarizer_openai_compat.asyncio.sleep",
        fake_sleep,
    )

    payload = {
        "heading": "Test heading",
        "summary": "Detailed summary paragraph.",
        "bullets": [{"text": f"Bullet {i}", "timestamp_sec": i * 60} for i in range(1, 6)],
    }
    calls = 0

    class _RateLimitCompletions:
        async def create(self, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("Error code: 429 - rate limit exceeded")
            class Msg:
                content = json.dumps(payload)

            class Choice:
                message = Msg()

            class Resp:
                choices = [Choice()]

            return Resp()

    summarizer = OpenAICompatSummarizer(
        base_url="http://test",
        model="test",
        api_key="x",
        max_retries=1,
    )
    summarizer._client = type(  # noqa: SLF001
        "C",
        (),
        {"chat": type("Chat", (), {"completions": _RateLimitCompletions()})()},
    )()

    video = Video(
        video_id="abc12345678",
        title="Test",
        channel_id="UCx",
        channel_name="Channel",
        url="https://youtube.com/watch?v=abc12345678",
    )
    transcript = Transcript(
        video_id="abc12345678",
        text="Hello world transcript",
        source=TranscriptSource.SUBTITLE,
    )
    summary = await summarizer.summarize(transcript, video)

    assert summary.heading == payload["heading"]
    assert calls == 2
    assert sleep_calls == [60.0]
