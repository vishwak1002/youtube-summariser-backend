from __future__ import annotations

import re
from dataclasses import dataclass

from ytsummariser.domain.youtube import extract_video_id

_YOUTUBE_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.)?"
    r"(?:youtube\.com/watch\?[^\s,;\"']+|youtu\.be/[a-zA-Z0-9_-]{11}|youtube\.com/shorts/[a-zA-Z0-9_-]{11})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedLine:
    line_number: int
    raw_line: str
    video_id: str | None = None
    url: str | None = None
    error: str | None = None
    disposition: str | None = None


def parse_url_file(content: str) -> list[ParsedLine]:
    results: list[ParsedLine] = []
    seen_video_ids: set[str] = set()

    for index, raw in enumerate(content.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        video_id, url, error = _extract_from_line(line)
        if video_id is None and _is_probable_csv_header(line):
            continue

        parsed = ParsedLine(
            line_number=index,
            raw_line=raw,
            video_id=video_id,
            url=url,
            error=error,
        )

        if video_id is None:
            parsed = ParsedLine(
                line_number=index,
                raw_line=raw,
                error=error or "No valid YouTube URL found",
                disposition="invalid",
            )
            results.append(parsed)
            continue

        if video_id in seen_video_ids:
            results.append(
                ParsedLine(
                    line_number=index,
                    raw_line=raw,
                    video_id=video_id,
                    url=url,
                    disposition="duplicate_in_file",
                    error="Duplicate video in file",
                )
            )
            continue

        seen_video_ids.add(video_id)
        results.append(parsed)

    return results


def _extract_from_line(line: str) -> tuple[str | None, str | None, str | None]:
    try:
        video_id = extract_video_id(line)
        return video_id, line, None
    except ValueError:
        pass

    for match in _YOUTUBE_URL_RE.finditer(line):
        candidate = match.group(0)
        try:
            video_id = extract_video_id(candidate)
            return video_id, candidate, None
        except ValueError:
            continue

    return None, None, f"Could not extract video ID from: {line}"


def _is_probable_csv_header(line: str) -> bool:
    lower = line.lower()
    if "http" in lower or "youtu" in lower:
        return False
    return "," in line and "url" in lower
