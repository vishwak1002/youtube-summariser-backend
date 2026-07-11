from __future__ import annotations

import json

from pydantic import BaseModel, Field, ValidationError, field_validator


class SummaryBulletModel(BaseModel):
    text: str = Field(min_length=1)
    timestamp_sec: int = Field(ge=0)


class StructuredSummary(BaseModel):
    heading: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=4000)
    bullets: list[SummaryBulletModel] = Field(min_length=5, max_length=10)

    @field_validator("heading", "summary")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()


class ChunkPartialSummary(BaseModel):
    segment_summary: str = Field(min_length=1, max_length=1500)
    points: list[SummaryBulletModel] = Field(min_length=1, max_length=5)

    @field_validator("segment_summary")
    @classmethod
    def strip_segment(cls, value: str) -> str:
        return value.strip()


def parse_chunk_partial_json(raw: str) -> ChunkPartialSummary:
    """Parse chunk map output; coerce final-summary-shaped JSON when the model drifts."""
    try:
        return ChunkPartialSummary.model_validate_json(raw)
    except ValidationError:
        pass

    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("chunk response must be a JSON object")

    segment_summary = (
        data.get("segment_summary")
        or data.get("summary")
        or data.get("tldr")
        or data.get("heading")
        or ""
    )
    if isinstance(segment_summary, str):
        segment_summary = segment_summary.strip()
    else:
        segment_summary = ""

    points_raw = data.get("points") or data.get("bullets") or []
    if not isinstance(points_raw, list):
        points_raw = []

    if not segment_summary and points_raw:
        first = points_raw[0]
        if isinstance(first, dict):
            segment_summary = str(first.get("text", "")).strip()

    if not segment_summary:
        raise ValueError("chunk response missing segment_summary text")

    if not points_raw:
        points_raw = [{"text": segment_summary[:200], "timestamp_sec": 0}]

    points = [SummaryBulletModel.model_validate(item) for item in points_raw[:5]]
    return ChunkPartialSummary(segment_summary=segment_summary, points=points)
