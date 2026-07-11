from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from ytsummariser.api.container import AppContainer
from ytsummariser.api.routes import router
from ytsummariser.config import Settings


@pytest.fixture
def poll_client() -> TestClient:
    poll_channels = AsyncMock()
    poll_channels.poll_all = AsyncMock(return_value=2)
    poll_channels.poll_one = AsyncMock(return_value=1)

    container = AppContainer(
        settings=Settings(gemini_api_key="test"),
        conn=None,  # type: ignore[arg-type]
        jobs=None,  # type: ignore[arg-type]
        batches=None,  # type: ignore[arg-type]
        summaries=None,  # type: ignore[arg-type]
        channels=None,  # type: ignore[arg-type]
        transcript=None,  # type: ignore[arg-type]
        summarizer=None,  # type: ignore[arg-type]
        embedder=None,  # type: ignore[arg-type]
        embedding_store=None,  # type: ignore[arg-type]
        chroma_lifecycle=None,
        summarize_use_case=None,  # type: ignore[arg-type]
        import_batch=None,  # type: ignore[arg-type]
        hybrid_search=None,  # type: ignore[arg-type]
        chat_video=None,  # type: ignore[arg-type]
        channel_monitor=None,  # type: ignore[arg-type]
        poll_channels=poll_channels,
    )

    app = FastAPI()
    app.include_router(router)
    app.state.container = container
    return TestClient(app)


def test_poll_all_channels(poll_client: TestClient) -> None:
    response = poll_client.post("/api/channels/poll", json={"reconcile": False})
    assert response.status_code == 200
    body = response.json()
    assert body == {"enqueued": 2, "reconcile": False, "channel_id": None}


def test_poll_single_channel(poll_client: TestClient) -> None:
    response = poll_client.post(
        "/api/channels/poll",
        json={"channel_id": "UC123", "reconcile": False},
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {"enqueued": 1, "reconcile": False, "channel_id": "UC123"}


def test_poll_unknown_channel_returns_404(poll_client: TestClient) -> None:
    container = poll_client.app.state.container
    container.poll_channels.poll_one = AsyncMock(return_value=None)

    response = poll_client.post(
        "/api/channels/poll",
        json={"channel_id": "missing", "reconcile": False},
    )
    assert response.status_code == 404


def test_poll_reconcile_flag_passed_through(poll_client: TestClient) -> None:
    container = poll_client.app.state.container
    container.poll_channels.poll_all = AsyncMock(return_value=0)

    response = poll_client.post("/api/channels/poll", json={"reconcile": True})
    assert response.status_code == 200
    container.poll_channels.poll_all.assert_awaited_once_with(reconcile=True)


def test_poll_all_raises_502_on_monitor_error(poll_client: TestClient) -> None:
    container = poll_client.app.state.container
    container.poll_channels.poll_all = AsyncMock(side_effect=RuntimeError("RSS timeout"))

    response = poll_client.post("/api/channels/poll", json={"reconcile": False})

    assert response.status_code == 502
    assert "Could not fetch channel feed" in response.json()["detail"]


def test_poll_one_raises_502_on_monitor_error(poll_client: TestClient) -> None:
    container = poll_client.app.state.container
    container.poll_channels.poll_one = AsyncMock(side_effect=RuntimeError("RSS timeout"))

    response = poll_client.post(
        "/api/channels/poll",
        json={"channel_id": "UC123", "reconcile": False},
    )

    assert response.status_code == 502
    assert "Could not fetch channel feed" in response.json()["detail"]
