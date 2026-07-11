from ytsummariser.adapters.export_obsidian import export_obsidian_markdown


def test_export_obsidian_markdown_frontmatter():
    detail = {
        "video_id": "abc123",
        "title": 'Test "Video"',
        "channel_name": "Test Channel",
        "url": "https://www.youtube.com/watch?v=abc123",
        "heading": "Short heading",
        "summary": "Short summary.",
        "created_at": "2026-07-02T12:00:00Z",
        "transcript_source": "ytdlp",
        "bullets": [
            {"text": "First point", "timestamp_sec": 65},
            {"text": "Second point", "timestamp_sec": 130},
        ],
    }
    md = export_obsidian_markdown(detail)
    assert md.startswith("---")
    assert "video_id: abc123" in md
    assert "## Short heading" in md
    assert "Short summary." in md
    assert "## Key points" in md
    assert "[1:05]" in md
    assert "First point" in md
    assert "tags: [youtube, summary]" in md
