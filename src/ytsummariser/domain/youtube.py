from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import parse_qs, urlparse

_YOUTUBE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{11}$")

# YouTube Shorts max upload length; also used when RSS includes duration but watch URL.
SHORTS_MAX_DURATION_SEC = 180


def is_youtube_short_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        return parsed.path.startswith("/shorts/")
    return False


def is_youtube_short(*, url: str, duration_sec: int | None = None) -> bool:
    """True for /shorts/ URLs and for RSS entries with Shorts-length duration."""
    if is_youtube_short_url(url):
        return True
    if duration_sec is not None and 0 < duration_sec <= SHORTS_MAX_DURATION_SEC:
        return True
    return False


def extract_video_id(url_or_id: str) -> str:
    value = url_or_id.strip()
    if _YOUTUBE_ID_RE.match(value):
        return value
    parsed = urlparse(value)
    if parsed.hostname in {"youtu.be", "www.youtu.be"}:
        vid = parsed.path.lstrip("/").split("/")[0]
        if _YOUTUBE_ID_RE.match(vid):
            return vid
    if parsed.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            qs = parse_qs(parsed.query)
            if vid := qs.get("v", [None])[0]:
                if _YOUTUBE_ID_RE.match(vid):
                    return vid
        if parsed.path.startswith("/shorts/"):
            vid = parsed.path.split("/")[2]
            if _YOUTUBE_ID_RE.match(vid):
                return vid
    raise ValueError(f"Could not extract video ID from: {url_or_id}")


def published_at_from_ytdlp_meta(meta: dict) -> datetime | None:
    """Parse upload date from yt-dlp --dump-json metadata."""
    for key in ("timestamp", "release_timestamp"):
        raw = meta.get(key)
        if raw is not None:
            try:
                return datetime.utcfromtimestamp(int(raw))
            except (TypeError, ValueError, OSError):
                continue

    upload_date = meta.get("upload_date")
    if upload_date is not None:
        text = str(upload_date)
        if len(text) == 8 and text.isdigit():
            try:
                return datetime(int(text[:4]), int(text[4:6]), int(text[6:8]))
            except ValueError:
                return None
    return None
