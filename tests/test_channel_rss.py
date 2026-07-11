from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest

from ytsummariser.adapters.channel_rss import RssChannelMonitor, _parse_entry_datetime
from ytsummariser.domain.entities import Channel


def test_parse_entry_datetime_from_iso8601_published():
    entry = {"published": "2026-07-01T16:33:28+00:00"}
    assert _parse_entry_datetime(entry) == datetime(2026, 7, 1, 16, 33, 28)


def test_parse_entry_datetime_prefers_published_parsed():
    entry = {
        "published": "2026-07-01T16:33:28+00:00",
        "published_parsed": (2026, 7, 1, 16, 33, 28, 2, 182, 0),
    }
    assert _parse_entry_datetime(entry) == datetime(2026, 7, 1, 16, 33, 28)


def test_parse_entry_datetime_falls_back_to_rfc2822():
    entry = {"published": "Wed, 01 Jul 2026 16:33:28 GMT"}
    assert _parse_entry_datetime(entry) == datetime(2026, 7, 1, 16, 33, 28)


@pytest.mark.asyncio
async def test_list_new_videos_parses_youtube_iso_dates():
    channel = Channel(
        channel_id="UC123",
        name="Test",
        rss_url="https://example.com/feed",
        subscribed_at=datetime(2026, 7, 1, 0, 0, 0),
    )
    fake_feed = type(
        "Feed",
        (),
        {
            "entries": [
                {
                    "link": "https://www.youtube.com/watch?v=new22222222",
                    "title": "New video",
                    "published": "2026-07-02T12:00:00+00:00",
                    "published_parsed": (2026, 7, 2, 12, 0, 0, 3, 183, 0),
                }
            ]
        },
    )()

    monitor = RssChannelMonitor()
    with patch("ytsummariser.adapters.channel_rss.feedparser.parse", return_value=fake_feed):
        videos = await monitor.list_new_videos(channel, since=datetime(2026, 7, 1, 0, 0, 0))

    assert len(videos) == 1
    assert videos[0].video_id == "new22222222"
    assert videos[0].published_at == datetime(2026, 7, 2, 12, 0, 0)
