import json

from ytsummariser.domain.summary_schema import StructuredSummary, parse_chunk_partial_json
from ytsummariser.domain.youtube import extract_video_id


def test_extract_video_id_from_url():
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_extract_video_id_raw():
    assert extract_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_structured_summary_valid():
    data = {
        "heading": "How transformers changed NLP",
        "summary": "The video explains attention mechanisms and why they scale. It walks through training and deployment tradeoffs.",
        "bullets": [
            {"text": "Point one", "timestamp_sec": 10},
            {"text": "Point two", "timestamp_sec": 20},
            {"text": "Point three", "timestamp_sec": 30},
            {"text": "Point four", "timestamp_sec": 40},
            {"text": "Point five", "timestamp_sec": 50},
        ],
    }
    parsed = StructuredSummary.model_validate(data)
    assert parsed.heading == data["heading"]
    assert len(parsed.bullets) == 5


def test_structured_summary_rejects_fewer_than_five_bullets():
    data = {
        "heading": "Overview",
        "summary": "Detailed overview text.",
        "bullets": [{"text": f"p{i}", "timestamp_sec": i} for i in range(3)],
    }
    try:
        StructuredSummary.model_validate(data)
        assert False, "expected validation error"
    except Exception:
        pass


def test_parse_chunk_partial_accepts_final_summary_shape():
    raw = json.dumps(
        {
            "heading": "Introduction to testing",
            "summary": "They introduce the main topic.",
            "bullets": [{"text": "First claim", "timestamp_sec": 57}],
        }
    )
    parsed = parse_chunk_partial_json(raw)
    assert parsed.segment_summary == "They introduce the main topic."
    assert len(parsed.points) == 1
    assert parsed.points[0].timestamp_sec == 57


def test_parse_chunk_partial_falls_back_to_heading_and_bullets():
    raw = json.dumps(
        {
            "heading": "Segment overview",
            "bullets": [{"text": "Key idea", "timestamp_sec": 120}],
        }
    )
    parsed = parse_chunk_partial_json(raw)
    assert parsed.segment_summary == "Segment overview"
    assert parsed.points[0].text == "Key idea"
