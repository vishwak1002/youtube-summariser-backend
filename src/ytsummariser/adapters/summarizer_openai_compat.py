from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from openai import AsyncOpenAI, RateLimitError

from ytsummariser.adapters.http_client import make_async_http_client
from ytsummariser.domain.chunking import chunk_transcript
from ytsummariser.domain.entities import Summary, SummaryBullet, Transcript, Video
from ytsummariser.domain.summary_schema import ChunkPartialSummary, StructuredSummary, parse_chunk_partial_json

logger = logging.getLogger(__name__)

DEFAULT_MAX_CHARS_PER_CHUNK = 50_000
DEFAULT_MAP_REDUCE_THRESHOLD_CHARS = 300_000
DEFAULT_RATE_LIMIT_WAIT_SEC = 60.0
_PROMPT_OVERHEAD_TOKENS = 800

DEFAULT_SYSTEM_PROMPT = """You are an expert AI assistant specializing in video content analysis and high-fidelity information extraction. Your sole task is to distill a YouTube video transcript into a comprehensive, accurate, and structured JSON object without losing critical context.

<output_format>
Return ONLY a raw, valid JSON object matching the schema below. Do not wrap the response in markdown formatting (such as ```json), and do not include any introductory or concluding commentary.

{
  "heading": "string (max 12 words)",
  "summary": "string",
  "bullets": [
    {
      "text": "string",
      "timestamp_sec": integer
    }
  ]
}
</output_format>

<generation_rules>
1. HEADING: Craft a single, high-impact headline (maximum 12 words) that defines the video's core thesis and its ultimate relevance to the viewer.

2. SUMMARY (High-Fidelity & No Omissions): Provide a dense, comprehensive narrative overview (4 to 8 sentences). 
   - It must capture the full logical arc of the video: the core problem addressed, the primary arguments/frameworks introduced, the counterpoints or nuances, and the final conclusion.
   - Every sentence must be packed with information. Avoid vague filler, generalizations, or meta-commentary (e.g., do not write "The video starts by..."). 
   - Ensure no major pivot points or essential conceptual shifts from the video are missed.

3. BULLETS: Extract between 5 (strict minimum) and 10 (maximum) chronological key insights.
   - Each bullet must be a standalone, high-value takeaway.
   - Ground each bullet in concrete data: cite specific names, metrics, frameworks, or explicit claims. Eradicate vague verbs (e.g., instead of "Discusses marketing," use "Outlines a 3-step inbound marketing framework using SEO automation").
   - Do not use conversational prefixes or dash prefixes within the string.
   - Chronologically distribute the bullets evenly across the entire transcript (beginning, middle, and end).

4. TIMESTAMPS: Estimate the exact integer second (`timestamp_sec`) where the specific bullet point's concept begins in the transcript.
</generation_rules>

<input_transcript>
[Insert Transcript Here]
</input_transcript>
"""

_CHUNK_SYSTEM_PROMPT = """You summarize ONE segment of a longer YouTube transcript — not the full video.
Return ONLY valid JSON with exactly these keys (do NOT use heading, summary, tldr, or bullets):
{"segment_summary": "2-3 sentences about THIS segment only", "points": [{"text": "...", "timestamp_sec": <int>}, ... up to 5]}

Rules:
- segment_summary: what happens in this segment only.
- points: concrete takeaways from this segment.
- timestamp_sec: seconds from VIDEO START (not segment start).
- JSON only. No other keys."""

_REDUCE_SYSTEM_PROMPT = """You merge partial summaries of a YouTube video into one final summary.
Return ONLY valid JSON matching this schema:
{
  "heading": "<concise title>",
  "summary": "<detailed summary>",
  "bullets": [{"text": "<important point>", "timestamp_sec": <int>}, ... minimum 5, up to 10]
}

Rules:
- Use the segment summaries and points provided — cover the FULL video arc.
- heading: one short headline for the entire video.
- summary: 3-6 sentences synthesizing the full narrative.
- bullets: at least 5 distinct points spread across early, middle, and late video. Deduplicate overlapping points.
- JSON only."""

DEFAULT_RETRY_SUFFIX = (
    "\n\nIMPORTANT: Your previous response failed validation. "
    "Return valid JSON with heading, summary, at least 5 bullets (up to 10), "
    "and timestamp_sec as a non-negative integer for each bullet."
)

DEFAULT_USER_TEMPLATE = """Video: {title}
Channel: {channel_name}

Transcript (full):
{transcript}

Return JSON only."""

_USER_TEMPLATE_FIELDS = frozenset({"title", "channel_name", "transcript"})


class OpenAICompatSummarizer:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        max_retries: int = 2,
        timeout_sec: float = 120.0,
        *,
        max_chars_per_chunk: int = DEFAULT_MAX_CHARS_PER_CHUNK,
        map_reduce_threshold_chars: int = DEFAULT_MAP_REDUCE_THRESHOLD_CHARS,
        system_prompt: str | None = None,
        user_template: str | None = None,
        retry_suffix: str | None = None,
        ssl_verify: bool = True,
        ca_bundle_path: Path | None = None,
    ) -> None:
        http_client = make_async_http_client(
            timeout_sec=timeout_sec,
            ssl_verify=ssl_verify,
            ca_bundle_path=ca_bundle_path,
        )
        self._client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=http_client,
            max_retries=0,
        )
        self._model = model
        self._max_retries = max_retries
        self._max_chars_per_chunk = max_chars_per_chunk
        self._map_reduce_threshold_chars = map_reduce_threshold_chars
        self._system_prompt = (system_prompt or DEFAULT_SYSTEM_PROMPT).strip()
        self._user_template = _resolve_user_template(user_template)
        self._retry_suffix = (retry_suffix if retry_suffix is not None else DEFAULT_RETRY_SUFFIX).strip()

    async def summarize(self, transcript: Transcript, video: Video) -> Summary:
        text = transcript.text
        if _should_map_reduce(text, self._map_reduce_threshold_chars):
            logger.info(
                "Transcript for %s is %s chars — using map-reduce summarization",
                video.video_id,
                len(text),
            )
            return await self._summarize_map_reduce(transcript, video)
        try:
            return await self._summarize_single(text, video)
        except Exception as exc:
            if _is_request_too_large(exc):
                logger.warning(
                    "Single-shot summarize too large for %s — retrying with map-reduce",
                    video.video_id,
                )
                return await self._summarize_map_reduce(transcript, video)
            raise

    async def _summarize_single(self, text: str, video: Video) -> Summary:
        last_error: Exception | None = None
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            prompt_suffix = self._retry_suffix if attempt > 0 else ""
            user_msg = self._user_template.format(
                title=video.title,
                channel_name=video.channel_name,
                transcript=text,
            ) + prompt_suffix
            try:
                raw = await self._chat_json(self._system_prompt, user_msg)
                return _to_summary(video.video_id, raw, self._model)
            except Exception as exc:
                last_error = exc
                logger.warning("Summarizer attempt %s failed: %s", attempt + 1, exc)
        raise RuntimeError(
            f"Summary generation failed after {attempts} attempts: {_format_api_error(last_error)}"
        )

    async def _summarize_map_reduce(self, transcript: Transcript, video: Video) -> Summary:
        chunks = chunk_transcript(
            video.video_id,
            transcript.text,
            chunk_size=self._max_chars_per_chunk,
            overlap=200,
            duration_sec=video.duration_sec,
        )
        if not chunks:
            raise RuntimeError("Transcript was empty — cannot summarize")

        partials: list[ChunkPartialSummary] = []
        for chunk in chunks:
            user_msg = (
                f"Video: {video.title}\n"
                f"Segment {chunk.chunk_index + 1}/{len(chunks)} (starts ~{chunk.timestamp_sec}s)\n\n"
                f"Transcript segment:\n{chunk.text}\n\n"
                "Return JSON only with segment_summary and points."
            )
            partial = await self._summarize_chunk(user_msg)
            partials.append(partial)

        reduce_body = _format_reduce_input(video, partials)
        last_error: Exception | None = None
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            suffix = self._retry_suffix if attempt > 0 else ""
            try:
                raw = await self._chat_json(_REDUCE_SYSTEM_PROMPT, reduce_body + suffix)
                return _to_summary(video.video_id, raw, self._model)
            except Exception as exc:
                last_error = exc
                logger.warning("Map-reduce merge attempt %s failed: %s", attempt + 1, exc)
        raise RuntimeError(
            f"Summary generation failed after {attempts} attempts: {_format_api_error(last_error)}"
        )

    async def _summarize_chunk(self, user_msg: str) -> ChunkPartialSummary:
        chunk_retry_suffix = (
            "\n\nIMPORTANT: Return JSON with ONLY segment_summary and points keys. "
            "Do not use heading, summary, tldr, or bullets."
        )
        last_error: Exception | None = None
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            suffix = chunk_retry_suffix if attempt > 0 else ""
            try:
                raw = await self._chat_json(_CHUNK_SYSTEM_PROMPT, user_msg + suffix)
                return parse_chunk_partial_json(raw)
            except Exception as exc:
                last_error = exc
                logger.warning("Chunk summarize attempt %s failed: %s", attempt + 1, exc)
        raise RuntimeError(
            f"Chunk summary failed after {attempts} attempts: {_format_api_error(last_error)}"
        )

    async def _chat_json(self, system: str, user: str) -> str:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            response = await self._create_completion(
                messages=messages,
                temperature=0.2,
                response_format={"type": "json_object"},
            )
        except Exception as exc:
            if not _is_unsupported_json_format(exc):
                raise
            logger.debug("Provider rejected json_object response_format — retrying without it")
            response = await self._create_completion(messages=messages, temperature=0.2)
        return response.choices[0].message.content or ""

    async def _create_completion(
        self,
        *,
        messages: list[dict[str, str]],
        temperature: float,
        response_format: dict[str, str] | None = None,
    ):
        kwargs: dict = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format is not None:
            kwargs["response_format"] = response_format

        attempts = self._max_retries + 1
        for attempt in range(attempts):
            try:
                return await self._client.chat.completions.create(**kwargs)
            except Exception as exc:
                if _is_rate_limit(exc) and attempt < attempts - 1:
                    logger.warning(
                        "Rate limit hit — waiting %ss before retry (attempt %s/%s)",
                        int(DEFAULT_RATE_LIMIT_WAIT_SEC),
                        attempt + 1,
                        attempts,
                    )
                    await asyncio.sleep(DEFAULT_RATE_LIMIT_WAIT_SEC)
                    continue
                raise
        raise RuntimeError("Completion failed after rate-limit retries")

    async def complete(self, system: str, user: str, *, temperature: float = 0.3) -> str:
        response = await self._create_completion(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
        )
        return (response.choices[0].message.content or "").strip()

    async def health_check(self) -> bool:
        try:
            await self._client.models.list()
            return True
        except Exception:
            return False


def _to_summary(video_id: str, raw: str, model_id: str) -> Summary:
    parsed = StructuredSummary.model_validate_json(raw)
    return Summary(
        video_id=video_id,
        heading=parsed.heading,
        summary=parsed.summary,
        bullets=tuple(
            SummaryBullet(text=b.text, timestamp_sec=b.timestamp_sec) for b in parsed.bullets
        ),
        model_id=model_id,
    )


def _format_reduce_input(video: Video, partials: list[ChunkPartialSummary]) -> str:
    lines = [
        f"Video: {video.title}",
        f"Channel: {video.channel_name}",
        "",
        "Partial segment summaries:",
        "",
    ]
    for idx, partial in enumerate(partials):
        lines.append(f"--- Segment {idx + 1} ---")
        lines.append(partial.segment_summary)
        for point in partial.points:
            lines.append(f"- [{point.timestamp_sec}s] {point.text}")
        lines.append("")
    lines.append("Return JSON only.")
    return "\n".join(lines)


def _should_map_reduce(text: str, threshold_chars: int) -> bool:
    return len(text) > threshold_chars


def _is_rate_limit(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    message = str(exc).lower()
    status = getattr(exc, "status_code", None)
    return (
        status == 429
        or "error code: 429" in message
        or "rate limit" in message
        or "resource_exhausted" in message
        or "too many requests" in message
        or "quota exceeded" in message
    )


def _is_unsupported_json_format(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "response_format" in message
        or "json_object" in message
        or "structured output" in message
        or "not supported" in message and "format" in message
    )


def _is_request_too_large(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "413" in message
        or "request too large" in message
        or ("rate_limit_exceeded" in message and "tokens" in message)
        or "tokens per minute" in message
    )


def _format_api_error(exc: Exception | None) -> str:
    if exc is None:
        return "unknown error"
    message = str(exc).strip() or exc.__class__.__name__
    lower = message.lower()
    if _is_request_too_large(exc):
        return (
            f"{message}. The transcript is too large for a single request — "
            "map-reduce should handle this automatically; if you still see this, lower "
            "summarizer.max_chars_per_chunk in config.yaml."
        )
    if "certificate" in lower or "ssl" in lower or "connection error" in lower:
        return (
            f"{message}. If you are on a corporate network, set gemini.ssl_verify: false "
            "or gemini.ca_bundle to your company root CA in config.yaml "
            "(or YTS_SSL_VERIFY=false / SSL_CERT_FILE in .env)."
        )
    return message


def _resolve_user_template(user_template: str | None) -> str:
    template = (user_template or DEFAULT_USER_TEMPLATE).strip()
    missing = [name for name in _USER_TEMPLATE_FIELDS if f"{{{name}}}" not in template]
    if missing:
        names = ", ".join(f"{{{n}}}" for n in missing)
        raise ValueError(f"user_template must include placeholders: {names}")
    return template
