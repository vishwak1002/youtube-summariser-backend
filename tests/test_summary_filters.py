from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.api.routes import router
from ytsummariser.domain.entities import Summary, SummaryBullet, Transcript, TranscriptSource, Video
from ytsummariser.domain.summary_query import SummaryListQuery, build_summary_list_query, sort_summary_items


@pytest.fixture
def repo() -> SqliteSummaryRepository:
    import sqlite3

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    return SqliteSummaryRepository(conn)


def _seed(
    repo: SqliteSummaryRepository,
    *,
    video_id: str,
    channel_id: str,
    channel_name: str,
    title: str,
    transcript_text: str,
    created_at: datetime,
    published_at: datetime | None,
) -> None:
    video = Video(
        video_id=video_id,
        title=title,
        channel_id=channel_id,
        channel_name=channel_name,
        url=f"https://youtube.com/watch?v={video_id}",
        published_at=published_at,
    )
    transcript = Transcript(
        video_id=video_id,
        text=transcript_text,
        source=TranscriptSource.SUBTITLE,
    )
    summary = Summary(
        video_id=video_id,
        heading=f"{title} heading",
        summary=f"{title} summary",
        bullets=tuple(SummaryBullet(text=f"p{i}", timestamp_sec=i * 10) for i in range(5)),
        model_id="test",
        created_at=created_at,
    )
    repo._save_sync(video, transcript, summary)  # noqa: SLF001


@pytest.fixture
def seeded_repo(repo: SqliteSummaryRepository) -> SqliteSummaryRepository:
    now = datetime.utcnow()
    _seed(
        repo,
        video_id="videoAlpha11",
        channel_id="UCalpha",
        channel_name="Alpha Channel",
        title="Alpha Video",
        transcript_text="alpha keyword content",
        created_at=now - timedelta(days=2),
        published_at=now - timedelta(days=10),
    )
    _seed(
        repo,
        video_id="videoBeta222",
        channel_id="UCbeta",
        channel_name="Beta Channel",
        title="Beta Video",
        transcript_text="beta keyword content",
        created_at=now - timedelta(days=40),
        published_at=now - timedelta(days=5),
    )
    _seed(
        repo,
        video_id="videoGamma33",
        channel_id="UCalpha",
        channel_name="Alpha Channel",
        title="Gamma Video",
        transcript_text="gamma alpha mix",
        created_at=now - timedelta(days=1),
        published_at=None,
    )
    return repo


@pytest.mark.asyncio
async def test_list_filtered_by_channel(seeded_repo: SqliteSummaryRepository):
    query = SummaryListQuery(channel_ids=("UCalpha",), limit=10)
    items = await seeded_repo.list_filtered(query)
    ids = {item["video_id"] for item in items}
    assert ids == {"videoAlpha11", "videoGamma33"}


@pytest.mark.asyncio
async def test_list_filtered_by_summarized_since(seeded_repo: SqliteSummaryRepository):
    since = datetime.utcnow() - timedelta(days=7)
    query = SummaryListQuery(summarized_since=since, limit=10)
    items = await seeded_repo.list_filtered(query)
    ids = {item["video_id"] for item in items}
    assert "videoBeta222" not in ids
    assert "videoAlpha11" in ids


@pytest.mark.asyncio
async def test_list_filtered_by_published_since_excludes_null(seeded_repo: SqliteSummaryRepository):
    since = datetime.utcnow() - timedelta(days=7)
    query = SummaryListQuery(published_since=since, limit=10)
    items = await seeded_repo.list_filtered(query)
    ids = {item["video_id"] for item in items}
    assert "videoGamma33" not in ids
    assert "videoBeta222" in ids


@pytest.mark.asyncio
async def test_list_filtered_sort_published_asc(seeded_repo: SqliteSummaryRepository):
    query = SummaryListQuery(sort="published_at_asc", limit=10)
    items = await seeded_repo.list_filtered(query)
    published_ids = [item["video_id"] for item in items if item.get("published_at")]
    assert published_ids[0] == "videoAlpha11"
    assert published_ids[-1] == "videoBeta222"


@pytest.mark.asyncio
async def test_list_filtered_sort_published_desc(seeded_repo: SqliteSummaryRepository):
    query = SummaryListQuery(sort="published_at_desc", limit=10)
    items = await seeded_repo.list_filtered(query)
    published_ids = [item["video_id"] for item in items if item.get("published_at")]
    assert published_ids[0] == "videoBeta222"


@pytest.mark.asyncio
async def test_search_filtered_with_channel(seeded_repo: SqliteSummaryRepository):
    query = SummaryListQuery(channel_ids=("UCalpha",), limit=10)
    items = await seeded_repo.search_filtered("alpha", query)
    ids = {item["video_id"] for item in items}
    assert ids <= {"videoAlpha11", "videoGamma33"}
    assert ids


@pytest.mark.asyncio
async def test_list_items_include_channel_id_and_published_at(seeded_repo: SqliteSummaryRepository):
    items = await seeded_repo.list_filtered(SummaryListQuery(limit=10))
    alpha = next(item for item in items if item["video_id"] == "videoAlpha11")
    assert alpha["channel_id"] == "UCalpha"
    assert alpha["published_at"]


def test_build_summary_list_query_invalid_preset():
    with pytest.raises(ValueError, match="summarized_preset"):
        build_summary_list_query(summarized_preset="bad")


def test_build_summary_list_query_invalid_sort():
    with pytest.raises(ValueError, match="sort"):
        build_summary_list_query(sort="title")


@pytest.mark.asyncio
async def test_list_filtered_offset(seeded_repo: SqliteSummaryRepository):
    page1 = await seeded_repo.list_filtered(SummaryListQuery(limit=1, offset=0, sort="published_at_desc"))
    page2 = await seeded_repo.list_filtered(SummaryListQuery(limit=1, offset=1, sort="published_at_desc"))
    assert len(page1) == 1
    assert len(page2) == 1
    assert page1[0]["video_id"] != page2[0]["video_id"]


@pytest.mark.asyncio
async def test_list_recent_delegates_to_filtered(seeded_repo: SqliteSummaryRepository):
    items = await seeded_repo.list_recent(limit=2)
    assert len(items) == 2


def test_sort_summary_items_null_published_at_sorts_last():
    items = [
        {"video_id": "a", "published_at": "2026-01-01T00:00:00Z"},
        {"video_id": "b", "published_at": None},
        {"video_id": "c", "published_at": "2026-06-01T00:00:00Z"},
    ]
    desc_ids = [item["video_id"] for item in sort_summary_items(items, "published_at_desc")]
    asc_ids = [item["video_id"] for item in sort_summary_items(items, "published_at_asc")]
    assert desc_ids == ["c", "a", "b"]
    assert asc_ids == ["a", "c", "b"]


@pytest.fixture
def filter_api_client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.container = object()
    return TestClient(app)


def test_list_summaries_invalid_preset_returns_422(filter_api_client: TestClient):
    response = filter_api_client.get("/api/summaries?summarized_preset=bad")
    assert response.status_code == 422


def test_list_summaries_limit_out_of_range_returns_422(filter_api_client: TestClient):
    response = filter_api_client.get("/api/summaries?limit=0")
    assert response.status_code == 422
    response = filter_api_client.get("/api/summaries?limit=9999")
    assert response.status_code == 422


def test_list_summaries_negative_offset_returns_422(filter_api_client: TestClient):
    response = filter_api_client.get("/api/summaries?offset=-1")
    assert response.status_code == 422
