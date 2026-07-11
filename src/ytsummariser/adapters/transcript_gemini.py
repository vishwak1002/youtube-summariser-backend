from __future__ import annotations

import base64
import logging
import mimetypes
import tempfile
from pathlib import Path

import httpx

from ytsummariser.adapters.http_client import make_async_http_client
from ytsummariser.adapters.subprocess_runner import run_subprocess
from ytsummariser.adapters.transcript_ytdlp import YtdlpTranscriptAdapter
from ytsummariser.domain.entities import Transcript, TranscriptSource, Video
from ytsummariser.domain.youtube import extract_video_id, published_at_from_ytdlp_meta

logger = logging.getLogger(__name__)

_GEMINI_API_ROOT = "https://generativelanguage.googleapis.com"
_INLINE_AUDIO_MAX_BYTES = 20 * 1024 * 1024
_TRANSCRIPTION_PROMPT = (
    "Generate a plain-text transcript of all spoken words in this audio. "
    "Output only the transcript text with no timestamps, labels, or commentary."
)


class GeminiTranscriptAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        max_duration_sec: int = 5400,
        timeout_sec: float = 600.0,
        ssl_verify: bool = True,
        ca_bundle_path: Path | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini API key is required for audio transcription")
        self._api_key = api_key
        self._model = model
        self._max_duration_sec = max_duration_sec
        self._timeout_sec = timeout_sec
        self._ssl_verify = ssl_verify
        self._ca_bundle_path = ca_bundle_path
        self._ytdlp = YtdlpTranscriptAdapter(max_duration_sec=max_duration_sec)

    async def fetch(self, video_url: str, video_id: str) -> Transcript:
        meta = await self._ytdlp.fetch_metadata(video_url)
        duration = meta.get("duration")
        if duration and int(duration) > self._max_duration_sec:
            raise ValueError(f"Video exceeds {self._max_duration_sec // 60} minute limit")

        with tempfile.TemporaryDirectory() as tmp:
            audio_path = await _download_audio(video_url, Path(tmp))
            mime_type = _audio_mime_type(audio_path)
            audio_bytes = audio_path.read_bytes()
            text = await self._transcribe_audio(audio_bytes, mime_type)
            if not text.strip():
                raise RuntimeError("Gemini transcript was empty")
            return Transcript(video_id=video_id, text=text, source=TranscriptSource.GEMINI)

    async def _transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        async with make_async_http_client(
            timeout_sec=self._timeout_sec,
            ssl_verify=self._ssl_verify,
            ca_bundle_path=self._ca_bundle_path,
        ) as client:
            if len(audio_bytes) <= _INLINE_AUDIO_MAX_BYTES:
                return await _generate_transcript(
                    client,
                    api_key=self._api_key,
                    model=self._model,
                    parts=[
                        {"text": _TRANSCRIPTION_PROMPT},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": base64.b64encode(audio_bytes).decode("ascii"),
                            }
                        },
                    ],
                )

            uploaded = await _upload_audio(client, self._api_key, audio_bytes, mime_type)
            try:
                return await _generate_transcript(
                    client,
                    api_key=self._api_key,
                    model=self._model,
                    parts=[
                        {"text": _TRANSCRIPTION_PROMPT},
                        {
                            "file_data": {
                                "mime_type": uploaded["mime_type"],
                                "file_uri": uploaded["file_uri"],
                            }
                        },
                    ],
                )
            finally:
                if file_name := uploaded.get("file_name"):
                    await _delete_uploaded_file(client, self._api_key, file_name)


class CompositeTranscriptAdapter:
    """Subtitle-first with Gemini audio transcription fallback."""

    def __init__(self, ytdlp: YtdlpTranscriptAdapter, gemini: GeminiTranscriptAdapter) -> None:
        self._ytdlp = ytdlp
        self._gemini = gemini

    async def fetch_metadata(self, video_url: str) -> dict:
        return await self._ytdlp.fetch_metadata(video_url)

    async def fetch(self, video_url: str, video_id: str) -> Transcript:
        try:
            return await self._ytdlp.fetch(video_url, video_id)
        except RuntimeError:
            return await self._gemini.fetch(video_url, video_id)

    async def video_from_url(self, video_url: str) -> Video:
        meta = await self.fetch_metadata(video_url)
        return Video(
            video_id=meta.get("id") or extract_video_id(video_url),
            title=meta.get("title") or "Unknown",
            channel_id=meta.get("channel_id") or "",
            channel_name=meta.get("channel") or meta.get("uploader") or "Unknown",
            url=video_url,
            published_at=published_at_from_ytdlp_meta(meta),
            duration_sec=int(meta["duration"]) if meta.get("duration") else None,
        )


async def _download_audio(video_url: str, tmp: Path) -> Path:
    audio_path = tmp / "audio.m4a"
    dl_cmd = [
        "yt-dlp",
        "-x",
        "--audio-format",
        "m4a",
        "-o",
        str(audio_path.with_suffix("")),
        video_url,
    ]
    code, _, stderr = await run_subprocess(dl_cmd, timeout_sec=600)
    if code != 0:
        raise RuntimeError(f"Audio download failed: {stderr.strip()}")

    audio_file = next(tmp.glob("audio.*"), None)
    if not audio_file:
        raise RuntimeError("Audio file not found after download")
    return audio_file


def _audio_mime_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed and guessed.startswith("audio/"):
        return guessed
    suffix = path.suffix.lower()
    if suffix in {".m4a", ".mp4"}:
        return "audio/mp4"
    if suffix == ".mp3":
        return "audio/mpeg"
    if suffix == ".webm":
        return "audio/webm"
    return "audio/mp4"


async def _upload_audio(
    client: httpx.AsyncClient,
    api_key: str,
    audio_bytes: bytes,
    mime_type: str,
) -> dict[str, str]:
    start_headers = {
        "x-goog-api-key": api_key,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(len(audio_bytes)),
        "X-Goog-Upload-Header-Content-Type": mime_type,
        "Content-Type": "application/json",
    }
    start_response = await client.post(
        f"{_GEMINI_API_ROOT}/upload/v1beta/files",
        headers=start_headers,
        json={"file": {"display_name": "ytsummariser-audio"}},
    )
    start_response.raise_for_status()
    upload_url = start_response.headers.get("x-goog-upload-url")
    if not upload_url:
        raise RuntimeError("Gemini file upload did not return an upload URL")

    upload_response = await client.post(
        upload_url,
        headers={
            "Content-Length": str(len(audio_bytes)),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        content=audio_bytes,
    )
    upload_response.raise_for_status()
    file_info = upload_response.json().get("file") or {}
    file_uri = file_info.get("uri")
    file_name = file_info.get("name")
    if not file_uri or not file_name:
        raise RuntimeError("Gemini file upload did not return file metadata")
    return {
        "file_uri": file_uri,
        "file_name": file_name,
        "mime_type": file_info.get("mimeType") or mime_type,
    }


async def _delete_uploaded_file(client: httpx.AsyncClient, api_key: str, file_name: str) -> None:
    try:
        response = await client.delete(
            f"{_GEMINI_API_ROOT}/v1beta/{file_name}",
            headers={"x-goog-api-key": api_key},
        )
        response.raise_for_status()
    except Exception:
        logger.warning("Failed to delete Gemini uploaded file %s", file_name)


async def _generate_transcript(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model: str,
    parts: list[dict],
) -> str:
    response = await client.post(
        f"{_GEMINI_API_ROOT}/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        json={"contents": [{"parts": parts}]},
    )
    response.raise_for_status()
    payload = response.json()
    text = _extract_response_text(payload)
    if not text:
        raise RuntimeError("Gemini returned no transcript text")
    return text


def _extract_response_text(payload: dict) -> str:
    candidates = payload.get("candidates") or []
    for candidate in candidates:
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        for part in parts:
            if text := part.get("text"):
                return str(text).strip()
    if error := payload.get("error"):
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise RuntimeError(f"Gemini transcription failed: {message}")
    return ""
