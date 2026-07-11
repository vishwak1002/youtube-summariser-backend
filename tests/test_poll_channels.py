"""Tests for channel RSS poll forward-only enqueue rules."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from ytsummariser.application.poll_channels import PollChannels
from ytsummariser.domain.entities import Channel, JobStatus, Video


@pytest.mark.asyncio
async def test_poll_enqueues_only_videos_after_subscribe() -> None:
    subscribed = datetime(2026, 1, 1, 12, 0, 0)
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=subscribed,
        last_polled_at=subscribed,
    )
    old_video = Video(
        video_id="old11111111",
        title="Old",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/watch?v=old11111111",
        published_at=subscribed - timedelta(hours=1),
    )
    new_video = Video(
        video_id="new22222222",
        title="New",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/watch?v=new22222222",
        published_at=subscribed + timedelta(hours=1),
    )

    channels = AsyncMock()
    channels.list_subscribed.return_value = [channel]
    channels.update_last_polled = AsyncMock()

    jobs = AsyncMock()
    jobs.get.return_value = None
    jobs.enqueue = AsyncMock(return_value=type("Job", (), {"status": JobStatus.PENDING})())

    summaries = AsyncMock()
    summaries.exists.return_value = False

    monitor = AsyncMock()
    monitor.list_new_videos.return_value = [old_video, new_video]

    poll = PollChannels(channels, jobs, summaries, monitor)
    enqueued = await poll.poll_all(reconcile=False)

    assert enqueued == 1
    jobs.enqueue.assert_awaited_once_with("new22222222", new_video.url)


@pytest.mark.asyncio
async def test_poll_skips_videos_without_publish_date() -> None:
    subscribed = datetime(2026, 1, 1, 12, 0, 0)
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=subscribed,
        last_polled_at=subscribed,
    )
    undated = Video(
        video_id="nodate1111",
        title="Undated",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/watch?v=nodate1111",
        published_at=None,
    )

    channels = AsyncMock()
    channels.list_subscribed.return_value = [channel]
    channels.update_last_polled = AsyncMock()

    jobs = AsyncMock()
    summaries = AsyncMock()
    summaries.exists.return_value = False

    monitor = AsyncMock()
    monitor.list_new_videos.return_value = [undated]

    poll = PollChannels(channels, jobs, summaries, monitor)
    enqueued = await poll.poll_all(reconcile=False)

    assert enqueued == 0
    jobs.enqueue.assert_not_called()


@pytest.mark.asyncio
async def test_poll_skips_youtube_shorts() -> None:
    subscribed = datetime(2026, 1, 1, 12, 0, 0)
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=subscribed,
        last_polled_at=subscribed,
    )
    short_video = Video(
        video_id="short111111",
        title="Short",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/shorts/short111111",
        published_at=subscribed + timedelta(hours=1),
        duration_sec=30,
    )
    regular_video = Video(
        video_id="long2222222",
        title="Regular",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/watch?v=long2222222",
        published_at=subscribed + timedelta(hours=2),
        duration_sec=600,
    )

    channels = AsyncMock()
    channels.list_subscribed.return_value = [channel]
    channels.update_last_polled = AsyncMock()

    jobs = AsyncMock()
    jobs.get.return_value = None
    jobs.enqueue = AsyncMock(return_value=type("Job", (), {"status": JobStatus.PENDING})())

    summaries = AsyncMock()
    summaries.exists.return_value = False

    monitor = AsyncMock()
    monitor.list_new_videos.return_value = [short_video, regular_video]

    poll = PollChannels(channels, jobs, summaries, monitor)
    enqueued = await poll.poll_all(reconcile=False)

    assert enqueued == 1
    jobs.enqueue.assert_awaited_once_with("long2222222", regular_video.url)


@pytest.mark.asyncio
async def test_poll_one_enqueues_for_target_channel() -> None:
    subscribed = datetime(2026, 1, 1, 12, 0, 0)
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=subscribed,
        last_polled_at=subscribed,
    )
    new_video = Video(
        video_id="new22222222",
        title="New",
        channel_id="UC123",
        channel_name="Test",
        url="https://www.youtube.com/watch?v=new22222222",
        published_at=subscribed + timedelta(hours=1),
    )

    channels = AsyncMock()
    channels.get.return_value = channel
    channels.update_last_polled = AsyncMock()

    jobs = AsyncMock()
    jobs.get.return_value = None
    jobs.enqueue = AsyncMock(return_value=type("Job", (), {"status": JobStatus.PENDING})())

    summaries = AsyncMock()
    summaries.exists.return_value = False

    monitor = AsyncMock()
    monitor.list_new_videos.return_value = [new_video]

    poll = PollChannels(channels, jobs, summaries, monitor)
    enqueued = await poll.poll_one("UC123", reconcile=False)

    assert enqueued == 1
    channels.get.assert_awaited_once_with("UC123")
    channels.list_subscribed.assert_not_called()
    jobs.enqueue.assert_awaited_once_with("new22222222", new_video.url)


@pytest.mark.asyncio
async def test_poll_one_unknown_channel_returns_none() -> None:
    channels = AsyncMock()
    channels.get.return_value = None

    poll = PollChannels(channels, AsyncMock(), AsyncMock(), AsyncMock())
    assert await poll.poll_one("missing") is None


@pytest.mark.asyncio
async def test_poll_one_reconcile_passes_subscribed_at_to_monitor() -> None:
    subscribed = datetime(2026, 1, 1, 12, 0, 0)
    polled = subscribed + timedelta(hours=2)
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=subscribed,
        last_polled_at=polled,
    )

    channels = AsyncMock()
    channels.get.return_value = channel
    channels.update_last_polled = AsyncMock()

    monitor = AsyncMock()
    monitor.list_new_videos.return_value = []

    poll = PollChannels(channels, AsyncMock(), AsyncMock(), monitor)
    await poll.poll_one("UC123", reconcile=True)

    monitor.list_new_videos.assert_awaited_once_with(channel, since=subscribed)
