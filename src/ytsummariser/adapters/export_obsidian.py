from __future__ import annotations

from datetime import datetime
from pathlib import Path


def export_obsidian_markdown(detail: dict, *, transcript_source: str | None = None) -> str:
    video_id = detail["video_id"]
    title = detail.get("title", video_id)
    channel = detail.get("channel_name", "Unknown")
    url = detail.get("url", f"https://www.youtube.com/watch?v={video_id}")
    heading = detail.get("heading", detail.get("tldr", ""))
    summary_text = detail.get("summary", detail.get("tldr", ""))
    created = detail.get("created_at", "")[:10]
    bullets = detail.get("bullets", [])

    frontmatter = "\n".join(
        [
            "---",
            f'title: "{_yaml_escape(title)}"',
            f"channel: \"{_yaml_escape(channel)}\"",
            f"video_id: {video_id}",
            f"url: {url}",
            f"created: {created}",
            f"transcript_source: {transcript_source or detail.get('transcript_source', 'unknown')}",
            "tags: [youtube, summary]",
            "---",
            "",
        ]
    )
    body_lines = [
        f"# {title}",
        "",
        f"**Channel:** {channel}",
        "",
        f"## {heading}",
        "",
        summary_text,
        "",
        "## Key points",
        "",
    ]
    for b in bullets:
        ts = int(b.get("timestamp_sec", 0))
        m, s = divmod(ts, 60)
        text = b.get("text", "")
        body_lines.append(f"- [{m}:{s:02d}]({url}&t={ts}s) {text}")
    body_lines.extend(["", f"[Watch on YouTube]({url})", ""])
    return frontmatter + "\n".join(body_lines)


def _yaml_escape(value: str) -> str:
    return value.replace('"', '\\"')


def default_export_path(video_id: str, title: str, base_dir: Path | None = None) -> Path:
    root = base_dir or Path.home() / "Documents" / "Obsidian" / "YouTube"
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in title)[:80].strip()
    return root / f"{safe} [{video_id}].md"
