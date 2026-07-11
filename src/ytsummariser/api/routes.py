from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from ytsummariser.adapters.channel_rss import resolve_channel
from ytsummariser.adapters.export_obsidian import default_export_path, export_obsidian_markdown
from ytsummariser.adapters.null_embedding import NullEmbeddingProvider
from ytsummariser.api.container import AppContainer
from ytsummariser.api.summary_query_params import parse_summary_list_query
from ytsummariser.domain.entities import Channel, JobStatus
from ytsummariser.domain.youtube import extract_video_id

router = APIRouter(prefix="/api")


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


ContainerDep = Annotated[AppContainer, Depends(get_container)]


class SummarizeRequest(BaseModel):
    url: str


class ChannelRequest(BaseModel):
    input: str


class ChannelEnqueueRequest(BaseModel):
    video_ids: list[str] = Field(min_length=1, max_length=50)


class ChannelPollRequest(BaseModel):
    channel_id: str | None = None
    reconcile: bool = False


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ExportResponse(BaseModel):
    path: str | None = None
    markdown: str


@router.get("/health")
async def health(container: ContainerDep) -> dict:
    has_api_key = bool(container.settings.resolved_api_key())
    llm_ok = has_api_key and await container.summarizer.health_check()
    if isinstance(container.embedder, NullEmbeddingProvider):
        embed_status = "not_supported"
        embed_ok = False
    else:
        embed_ok = has_api_key and await container.embedder.health_check()
        embed_status = "ok" if embed_ok else "unreachable"
    chroma_ok = await container.embedding_store.health_check()
    if container.settings.run_mode == "api":
        ytdlp_status = "worker"
    else:
        ytdlp_status = "ok" if shutil.which("yt-dlp") is not None else "missing"
    if not has_api_key:
        gemini_status = "missing_api_key"
    elif llm_ok:
        gemini_status = "ok"
    else:
        gemini_status = "unreachable"
    return {
        "backend": "ok",
        "run_mode": container.settings.run_mode,
        "llm": "ok" if llm_ok else "unreachable",
        "gemini": gemini_status,
        "yt_dlp": ytdlp_status,
        "embeddings": embed_status,
        "chromadb": "ok" if chroma_ok else "unavailable",
        "semantic_search": "hybrid" if container.semantic_search_enabled else "fts_only",
    }


@router.post("/videos/backfill-published-dates")
async def backfill_published_dates(container: ContainerDep) -> dict:
    """Fill published_at for existing videos via yt-dlp metadata (no re-summarization)."""
    return await container.backfill_published_dates()


@router.post("/videos/summarize", status_code=202)
async def summarize_video(body: SummarizeRequest, container: ContainerDep) -> dict:
    try:
        video_id = extract_video_id(body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if await container.summaries.exists(video_id):
        return {"job_id": video_id, "video_id": video_id, "status": JobStatus.COMPLETED}

    job = await container.jobs.get(video_id)
    if job and job.status in (JobStatus.PENDING, JobStatus.RUNNING):
        return {"job_id": video_id, "video_id": video_id, "status": job.status}

    job = await container.jobs.enqueue(video_id, body.url)
    return {"job_id": video_id, "video_id": video_id, "status": job.status}


@router.get("/jobs/active")
async def list_active_jobs(
    container: ContainerDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    jobs = await container.jobs.list_active(limit=limit)
    return {
        "items": [
            {
                "video_id": job.video_id,
                "status": job.status,
                "stage": job.stage,
                "error": job.error,
            }
            for job in jobs
        ]
    }


@router.get("/jobs/{video_id}")
async def get_job(video_id: str, container: ContainerDep) -> dict:
    job = await container.jobs.get(video_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "video_id": job.video_id,
        "status": job.status,
        "stage": job.stage,
        "error": job.error,
        "updated_at": job.updated_at.isoformat() + "Z",
    }


@router.get("/summaries")
async def list_summaries(
    container: ContainerDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    channel_id: list[str] = Query(default=[]),
    summarized_preset: str = "all",
    published_preset: str = "all",
    sort: str = "published_at_desc",
) -> dict:
    query = parse_summary_list_query(
        limit=limit,
        offset=offset,
        channel_id=channel_id,
        summarized_preset=summarized_preset,
        published_preset=published_preset,
        sort=sort,
    )
    items = await container.summaries.list_filtered(query)
    return {"items": items}


@router.get("/summaries/search")
async def search_summaries(q: str, container: ContainerDep, limit: int = 50) -> dict:
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query required")
    items = await container.summaries.search(q.strip(), limit=limit)
    return {"items": items, "query": q, "mode": "fts"}


@router.get("/search/semantic")
async def semantic_search(
    q: str,
    container: ContainerDep,
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    channel_id: list[str] = Query(default=[]),
    summarized_preset: str = "all",
    published_preset: str = "all",
    sort: str = "published_at_desc",
) -> dict:
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query required")
    query = parse_summary_list_query(
        limit=limit,
        offset=offset,
        channel_id=channel_id,
        summarized_preset=summarized_preset,
        published_preset=published_preset,
        sort=sort,
    )
    return await container.hybrid_search.search(q.strip(), filters=query)


@router.post("/videos/{video_id}/chat")
async def chat_video(video_id: str, body: ChatRequest, container: ContainerDep) -> dict:
    try:
        result = await container.chat_video.ask(video_id, body.question.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "answer": result.answer,
        "citations": [
            {"timestamp_sec": c.timestamp_sec, "excerpt": c.excerpt}
            for c in result.citations
        ],
    }


@router.post("/summaries/{video_id}/export")
async def export_summary(video_id: str, container: ContainerDep) -> ExportResponse:
    detail = await container.summaries.get_detail(video_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Summary not found")
    markdown = export_obsidian_markdown(detail)
    written: Path | None = None
    base = container.settings.obsidian_export_dir
    if base:
        written = default_export_path(
            video_id,
            detail.get("title", video_id),
            base_dir=base,
        )
        written.parent.mkdir(parents=True, exist_ok=True)
        written.write_text(markdown, encoding="utf-8")
    return ExportResponse(path=str(written) if written else None, markdown=markdown)


@router.get("/summaries/{video_id}")
async def get_summary(video_id: str, container: ContainerDep) -> dict:
    detail = await container.summaries.get_detail(video_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Summary not found")
    return detail


@router.delete("/summaries/{video_id}")
async def delete_summary(video_id: str, container: ContainerDep) -> dict:
    deleted = await container.summaries.delete(video_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Summary not found")
    try:
        await container.embedding_store.delete_video(video_id)
    except Exception:
        pass
    return {"video_id": video_id, "deleted": True}


@router.get("/videos/{video_id}/transcript")
async def get_transcript(video_id: str, container: ContainerDep) -> dict:
    detail = await container.summaries.get_transcript_detail(video_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Transcript not found")
    return detail


@router.post("/channels", status_code=201)
async def subscribe_channel(body: ChannelRequest, container: ContainerDep) -> dict:
    try:
        resolved = await resolve_channel(body.input)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = datetime.utcnow()
    channel = Channel(
        channel_id=resolved.channel_id,
        name=resolved.name,
        rss_url=resolved.rss_url,
        subscribed_at=now,
        last_polled_at=now,
    )
    try:
        recent = await container.poll_channels.fetch_recent_videos(channel)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not fetch channel feed: {exc}",
        ) from exc
    await container.channels.add(channel)
    return {
        "channel_id": channel.channel_id,
        "name": channel.name,
        "rss_url": channel.rss_url,
        "subscribed_at": channel.subscribed_at.isoformat() + "Z",
        "recent_videos": [_video_to_dict(v) for v in recent],
    }


@router.post("/channels/poll")
async def poll_channels(body: ChannelPollRequest, container: ContainerDep) -> dict:
    try:
        if body.channel_id:
            enqueued = await container.poll_channels.poll_one(
                body.channel_id,
                reconcile=body.reconcile,
            )
            if enqueued is None:
                raise HTTPException(status_code=404, detail="Channel not found")
        else:
            enqueued = await container.poll_channels.poll_all(reconcile=body.reconcile)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not fetch channel feed: {exc}",
        ) from exc
    return {
        "enqueued": enqueued,
        "reconcile": body.reconcile,
        "channel_id": body.channel_id,
    }


@router.post("/channels/{channel_id}/enqueue", status_code=202)
async def enqueue_channel_videos(
    channel_id: str,
    body: ChannelEnqueueRequest,
    container: ContainerDep,
) -> dict:
    channels = await container.channels.list_subscribed()
    if not any(c.channel_id == channel_id for c in channels):
        raise HTTPException(status_code=404, detail="Channel not found")

    accepted: list[dict] = []
    for video_id in body.video_ids:
        if await container.summaries.exists(video_id):
            accepted.append({"video_id": video_id, "status": JobStatus.COMPLETED})
            continue
        job = await container.jobs.get(video_id)
        if job and job.status in (JobStatus.PENDING, JobStatus.RUNNING):
            accepted.append({"video_id": video_id, "status": job.status})
            continue
        url = f"https://www.youtube.com/watch?v={video_id}"
        job = await container.jobs.enqueue(video_id, url)
        accepted.append({"video_id": video_id, "status": job.status})
    return {"items": accepted}


@router.get("/notifications/digest")
async def notification_digest(
    container: ContainerDep,
    since: str | None = None,
) -> dict:
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid since timestamp") from exc
    else:
        since_dt = datetime.utcnow() - timedelta(hours=container.settings.digest_interval_hours)

    count = await container.summaries.count_since(since_dt)
    titles = await container.summaries.list_titles_since(since_dt)
    return {
        "new_summary_count": count,
        "sample_titles": titles,
        "since": since_dt.isoformat() + "Z",
        "digest_interval_hours": container.settings.digest_interval_hours,
    }


@router.get("/channels")
async def list_channels(container: ContainerDep) -> dict:
    channels = await container.channels.list_subscribed()
    return {
        "items": [
            {
                "channel_id": c.channel_id,
                "name": c.name,
                "rss_url": c.rss_url,
                "subscribed_at": c.subscribed_at.isoformat() + "Z",
                "last_polled_at": c.last_polled_at.isoformat() + "Z" if c.last_polled_at else None,
            }
            for c in channels
        ]
    }


@router.delete("/channels/{channel_id}")
async def unsubscribe_channel(channel_id: str, container: ContainerDep) -> dict:
    removed = await container.channels.remove(channel_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Channel not found")
    return {"channel_id": channel_id, "deleted": True}


def _video_to_dict(video) -> dict:
    return {
        "video_id": video.video_id,
        "title": video.title,
        "url": video.url,
        "published_at": video.published_at.isoformat() + "Z" if video.published_at else None,
    }


def _parse_force(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


@router.post("/batches/import", status_code=202)
async def import_batch_file(
    container: ContainerDep,
    file: UploadFile = File(...),
    force: str | None = Form(default=None),
) -> dict:
    raw = await file.read()
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="File must be UTF-8 text") from exc

    if not content.strip():
        raise HTTPException(status_code=400, detail="No URLs found in file")

    force_flag = _parse_force(force)
    try:
        result = await container.import_batch.run(
            content,
            source_filename=file.filename,
            force=force_flag,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    batch = result.batch
    return {
        "batch_id": batch.batch_id,
        "status": batch.status,
        "summary": {
            "total_lines": batch.total_lines,
            "valid": batch.valid_count,
            "enqueued": batch.enqueued_count,
            "skipped": batch.skipped_count,
            "invalid": batch.invalid_count,
            "duplicate_in_file": result.duplicate_in_file_count,
        },
        "invalid_lines": result.invalid_lines,
        "items": result.items,
    }


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: str, container: ContainerDep) -> dict:
    status = await container.import_batch.get_status(batch_id)
    if not status:
        raise HTTPException(status_code=404, detail="Batch not found")
    return status
