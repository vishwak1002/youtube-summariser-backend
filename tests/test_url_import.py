from __future__ import annotations

from ytsummariser.domain.url_import import parse_url_file

VID1 = "dQw4w9WgXcQ"
VID2 = "abc12345678"
URL1 = f"https://www.youtube.com/watch?v={VID1}"
URL2 = f"https://youtu.be/{VID2}"


def test_parse_txt_one_url_per_line():
    content = f"{URL1}\n{URL2}\n"
    lines = parse_url_file(content)
    assert len(lines) == 2
    assert lines[0].video_id == VID1
    assert lines[1].video_id == VID2


def test_parse_skips_blank_lines_and_comments():
    content = f"# playlist export\n\n{URL1}\n\n"
    lines = parse_url_file(content)
    assert len(lines) == 1
    assert lines[0].video_id == VID1


def test_parse_csv_finds_url_in_row():
    content = f'title,url,notes\n"My video","{URL1}",ok\n'
    lines = parse_url_file(content)
    assert len(lines) == 1
    assert lines[0].video_id == VID1


def test_parse_marks_invalid_lines():
    content = f"{URL1}\nnot a url\n"
    lines = parse_url_file(content)
    assert lines[0].video_id == VID1
    assert lines[1].disposition == "invalid"
    assert lines[1].error


def test_parse_deduplicates_within_file():
    content = f"{URL1}\n{URL1}\n"
    lines = parse_url_file(content)
    assert lines[0].video_id == VID1
    assert lines[0].disposition is None
    assert lines[1].disposition == "duplicate_in_file"


def test_parse_raw_video_id():
    lines = parse_url_file(f"{VID2}\n")
    assert lines[0].video_id == VID2
