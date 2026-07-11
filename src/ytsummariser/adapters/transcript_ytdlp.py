from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ytsummariser.adapters.subprocess_runner import run_subprocess, run_subprocess_json
from ytsummariser.domain.entities import Transcript, TranscriptSource


class YtdlpTranscriptAdapter:
    def __init__(self, max_duration_sec: int = 5400) -> None:
        self._max_duration_sec = max_duration_sec

    async def fetch_metadata(self, video_url: str) -> dict:
        cmd = [
            "yt-dlp",
            "--dump-json",
            "--no-download",
            "--skip-download",
            video_url,
        ]
        return await run_subprocess_json(cmd, timeout_sec=120)

    async def fetch(self, video_url: str, video_id: str) -> Transcript:
        meta = await self.fetch_metadata(video_url)
        duration = meta.get("duration")
        if duration and int(duration) > self._max_duration_sec:
            raise ValueError(f"Video exceeds {self._max_duration_sec // 60} minute limit")

        with tempfile.TemporaryDirectory() as tmp:
            out_tpl = str(Path(tmp) / "subs")
            cmd = [
                "yt-dlp",
                "--write-auto-sub",
                "--write-sub",
                "--sub-lang",
                "en.*,en",
                "--sub-format",
                "vtt",
                "--skip-download",
                "-o",
                out_tpl,
                video_url,
            ]
            code, _, stderr = await run_subprocess(cmd, timeout_sec=180)
            if code != 0:
                raise RuntimeError(f"yt-dlp subtitle fetch failed: {stderr.strip()}")

            vtt_files = list(Path(tmp).glob("*.vtt"))
            if not vtt_files:
                raise RuntimeError("No subtitles available")

            text = _vtt_to_text(vtt_files[0].read_text())
            if not text.strip():
                raise RuntimeError("Subtitle file was empty")
            return Transcript(video_id=video_id, text=text, source=TranscriptSource.SUBTITLE)


def _vtt_to_text(raw: str) -> str:
    lines: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("WEBVTT") or "-->" in s or s.isdigit():
            continue
        if s.startswith("NOTE"):
            continue
        lines.append(s)
    return " ".join(lines)
