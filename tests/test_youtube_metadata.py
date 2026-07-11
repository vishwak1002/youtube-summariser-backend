from datetime import datetime

from ytsummariser.domain.youtube import is_youtube_short, is_youtube_short_url, published_at_from_ytdlp_meta


def test_is_youtube_short_url() -> None:
    assert is_youtube_short_url("https://www.youtube.com/shorts/abc12345678")
    assert not is_youtube_short_url("https://www.youtube.com/watch?v=abc12345678")


def test_is_youtube_short_by_duration() -> None:
    assert is_youtube_short(
        url="https://www.youtube.com/watch?v=abc12345678",
        duration_sec=45,
    )
    assert not is_youtube_short(
        url="https://www.youtube.com/watch?v=abc12345678",
        duration_sec=600,
    )


def test_published_at_from_timestamp() -> None:
    published = published_at_from_ytdlp_meta({"timestamp": 1_751_520_000})
    assert published == datetime.utcfromtimestamp(1_751_520_000)


def test_published_at_from_upload_date() -> None:
    published = published_at_from_ytdlp_meta({"upload_date": "20250703"})
    assert published == datetime(2025, 7, 3)


def test_published_at_missing() -> None:
    assert published_at_from_ytdlp_meta({}) is None
