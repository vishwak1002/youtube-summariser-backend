from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from ytsummariser.adapters.batch_sqlite import SqliteBatchRepository
from ytsummariser.adapters.job_sqlite import SqliteJobRepository
from ytsummariser.adapters.sqlite_db import init_schema
from ytsummariser.adapters.summary_sqlite import SqliteSummaryRepository
from ytsummariser.api.container import AppContainer
from ytsummariser.api.routes import router
from ytsummariser.application.import_batch import ImportBatch
from ytsummariser.config import Settings

VID1 = "dQw4w9WgXcQ"
URL1 = f"https://www.youtube.com/watch?v={VID1}"


@pytest.fixture
def client() -> TestClient:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema(conn)

    settings = Settings(gemini_api_key="test", database_path=Path("/tmp/yts-test.db"))
    batches = SqliteBatchRepository(conn)
    jobs = SqliteJobRepository(conn)
    summaries = SqliteSummaryRepository(conn)
    import_batch = ImportBatch(batches, jobs, summaries)

    container = AppContainer(
        settings=settings,
        conn=conn,
        jobs=jobs,
        batches=batches,
        summaries=summaries,
        channels=None,  # type: ignore[arg-type]
        transcript=None,  # type: ignore[arg-type]
        summarizer=None,  # type: ignore[arg-type]
        embedder=None,  # type: ignore[arg-type]
        embedding_store=None,  # type: ignore[arg-type]
        chroma_lifecycle=None,
        summarize_use_case=None,  # type: ignore[arg-type]
        import_batch=import_batch,
        hybrid_search=None,  # type: ignore[arg-type]
        chat_video=None,  # type: ignore[arg-type]
        channel_monitor=None,  # type: ignore[arg-type]
        poll_channels=None,  # type: ignore[arg-type]
    )

    app = FastAPI()
    app.include_router(router)
    app.state.container = container
    return TestClient(app)


def test_import_batch_api_returns_202(client: TestClient):
    content = f"{URL1}\nnot-a-url\n"
    response = client.post(
        "/api/batches/import",
        files={"file": ("urls.txt", io.BytesIO(content.encode()), "text/plain")},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "processing"
    assert body["summary"]["enqueued"] == 1
    assert body["summary"]["invalid"] == 1
    assert len(body["invalid_lines"]) == 1


def test_import_empty_file_returns_400(client: TestClient):
    response = client.post(
        "/api/batches/import",
        files={"file": ("empty.txt", io.BytesIO(b"   \n"), "text/plain")},
    )
    assert response.status_code == 400


def test_get_batch_status(client: TestClient):
    content = f"{URL1}\n"
    created = client.post(
        "/api/batches/import",
        files={"file": ("urls.txt", io.BytesIO(content.encode()), "text/plain")},
    ).json()
    batch_id = created["batch_id"]

    response = client.get(f"/api/batches/{batch_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["batch_id"] == batch_id
    assert body["progress"]["total"] == 1


def test_get_batch_missing_returns_404(client: TestClient):
    response = client.get("/api/batches/does-not-exist")
    assert response.status_code == 404
