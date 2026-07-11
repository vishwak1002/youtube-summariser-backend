#!/usr/bin/env python3
"""Manual pipeline validation — yt-dlp transcript → Gemini summarize."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Allow running from repo root without install
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ytsummariser.adapters.summarizer_openai_compat import OpenAICompatSummarizer
from ytsummariser.adapters.transcript_gemini import CompositeTranscriptAdapter, GeminiTranscriptAdapter
from ytsummariser.adapters.transcript_ytdlp import YtdlpTranscriptAdapter
from ytsummariser.config import Settings


async def main() -> int:
    parser = argparse.ArgumentParser(description="Validate yt-dlp + Gemini pipeline")
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("-o", "--output", type=Path, help="Write summary JSON here")
    args = parser.parse_args()

    settings = Settings.from_yaml()
    api_key = settings.resolved_api_key()
    if not api_key:
        print("Error: set GEMINI_API_KEY in your environment.", file=sys.stderr)
        return 1

    ytdlp = YtdlpTranscriptAdapter(max_duration_sec=settings.max_duration_sec)
    gemini_transcript = GeminiTranscriptAdapter(
        api_key=api_key,
        model=settings.resolved_chat_model(),
        max_duration_sec=settings.max_duration_sec,
        ssl_verify=settings.ssl_verify,
        ca_bundle_path=settings.ca_bundle_path,
    )
    transcript_adapter = CompositeTranscriptAdapter(ytdlp, gemini_transcript)
    summarizer = OpenAICompatSummarizer(
        base_url=settings.resolved_base_url(),
        model=settings.resolved_chat_model(),
        api_key=api_key,
        max_retries=settings.summarizer_max_retries,
        timeout_sec=settings.summarizer_timeout_sec,
        system_prompt=settings.summarizer_system_prompt,
        user_template=settings.summarizer_user_template,
        retry_suffix=settings.summarizer_retry_suffix,
        max_chars_per_chunk=settings.summarizer_max_chars_per_chunk,
        map_reduce_threshold_chars=settings.summarizer_map_reduce_threshold_chars,
    )

    print(f"Fetching metadata for {args.url}...")
    video = await transcript_adapter.video_from_url(args.url)
    print(f"  Title: {video.title}")
    print(f"  Channel: {video.channel_name}")

    print("Fetching transcript (subtitle-first)...")
    transcript = await transcript_adapter.fetch(args.url, video.video_id)
    print(f"  Source: {transcript.source}, length: {len(transcript.text)} chars")

    print(f"Summarizing via Gemini ({settings.resolved_chat_model()})...")
    summary = await summarizer.summarize(transcript, video)
    payload = {
        "video_id": video.video_id,
        "title": video.title,
        "heading": summary.heading,
        "summary": summary.summary,
        "bullets": [{"text": b.text, "timestamp_sec": b.timestamp_sec} for b in summary.bullets],
        "model_id": summary.model_id,
    }
    text = json.dumps(payload, indent=2)
    print(text)
    if args.output:
        args.output.write_text(text)
        print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
