from __future__ import annotations

import re
from datetime import datetime
from email.utils import parsedate_to_datetime

import feedparser

from ytsummariser.domain.entities import Channel, Video
from ytsummariser.domain.youtube import extract_video_id, is_youtube_short


class RssChannelMonitor:
    async def list_new_videos(self, channel: Channel, since: datetime | None) -> list[Video]:
        feed = feedparser.parse(channel.rss_url)
        videos: list[Video] = []
        for entry in feed.entries:
            link = entry.get("link") or ""
            try:
                video_id = extract_video_id(link)
            except ValueError:
                vid = entry.get("yt_videoid")
                if not vid:
                    continue
                video_id = vid
            published = _parse_entry_datetime(entry)
            if since and published and published <= since:
                continue
            duration_sec = _duration_from_entry(entry)
            if is_youtube_short(url=link, duration_sec=duration_sec):
                continue
            title = entry.get("title") or "Untitled"
            url = link if link.startswith("http") else f"https://www.youtube.com/watch?v={video_id}"
            videos.append(
                Video(
                    video_id=video_id,
                    title=title,
                    channel_id=channel.channel_id,
                    channel_name=channel.name,
                    url=url,
                    published_at=published,
                    duration_sec=duration_sec,
                )
            )
        return videos


def _parse_entry_datetime(entry: object) -> datetime | None:
    parsed = entry.get("published_parsed") if hasattr(entry, "get") else None
    if parsed:
        try:
            return datetime(*parsed[:6])
        except (TypeError, ValueError):
            pass

    raw = entry.get("published") if hasattr(entry, "get") else None
    if not raw and hasattr(entry, "get"):
        raw = entry.get("updated")
    if not raw:
        return None

    for parser in (_parse_iso_datetime, _parse_rfc2822_datetime):
        try:
            return parser(str(raw))
        except (TypeError, ValueError):
            continue
    return None


def _parse_iso_datetime(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)


def _parse_rfc2822_datetime(raw: str) -> datetime:
    return parsedate_to_datetime(raw).replace(tzinfo=None)


def _duration_from_entry(entry: object) -> int | None:
    media = getattr(entry, "media_content", None)
    if not media:
        return None
    items = media if isinstance(media, list) else [media]
    for item in items:
        raw = item.get("duration") if isinstance(item, dict) else None
        if raw is None:
            continue
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            continue
    return None


async def resolve_channel(input_value: str) -> Channel:
    """Resolve channel URL/handle/ID to Channel via yt-dlp."""
    from ytsummariser.adapters.subprocess_runner import run_subprocess_json

    url = input_value.strip()
    if not url.startswith("http"):
        if url.startswith("@"):
            url = f"https://www.youtube.com/{url}"
        elif url.startswith("UC"):
            url = f"https://www.youtube.com/channel/{url}"
        else:
            url = f"https://www.youtube.com/@{url.lstrip('@')}"

    meta = await run_subprocess_json(
        ["yt-dlp", "--dump-single-json", "--playlist-items", "1", url],
        timeout_sec=120,
    )
    channel_id = meta.get("channel_id") or meta.get("uploader_id") or ""
    name = meta.get("channel") or meta.get("uploader") or "Unknown"
    if not channel_id:
        raise ValueError("Could not resolve channel ID")
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    return Channel(channel_id=channel_id, name=name, rss_url=rss_url)
