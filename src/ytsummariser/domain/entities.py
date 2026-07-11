from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TranscriptSource(StrEnum):
    SUBTITLE = "subtitle"
    WHISPER = "whisper"
    GEMINI = "gemini"


@dataclass(frozen=True)
class Video:
    video_id: str
    title: str
    channel_id: str
    channel_name: str
    url: str
    published_at: datetime | None = None
    duration_sec: int | None = None


@dataclass(frozen=True)
class Transcript:
    video_id: str
    text: str
    source: TranscriptSource
    language: str = "en"


@dataclass(frozen=True)
class SummaryBullet:
    text: str
    timestamp_sec: int


@dataclass(frozen=True)
class Summary:
    video_id: str
    heading: str
    summary: str
    bullets: tuple[SummaryBullet, ...]
    model_id: str
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def full_text(self) -> str:
        parts = [self.heading, self.summary, *[b.text for b in self.bullets]]
        return "\n".join(parts)


@dataclass(frozen=True)
class Channel:
    channel_id: str
    name: str
    rss_url: str
    subscribed_at: datetime = field(default_factory=datetime.utcnow)
    last_polled_at: datetime | None = None


@dataclass
class ProcessingJob:
    video_id: str
    status: JobStatus
    error: str | None = None
    stage: str | None = None
    claimed_at: datetime | None = None
    lease_expires_at: datetime | None = None
    updated_at: datetime = field(default_factory=datetime.utcnow)
