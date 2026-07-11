from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from ytsummariser.api.container import AppContainer
from ytsummariser.config import Settings


@pytest.mark.asyncio
async def test_api_mode_skips_worker_loop():
    container = _minimal_container(Settings(gemini_api_key="test", run_mode="api"))
    container._start_shared_services = AsyncMock()  # noqa: SLF001
    container.start_worker = AsyncMock()

    await container.start_services()

    container._start_shared_services.assert_awaited_once()  # noqa: SLF001
    container.start_worker.assert_not_awaited()


@pytest.mark.asyncio
async def test_worker_mode_starts_worker_loop():
    container = _minimal_container(Settings(gemini_api_key="test", run_mode="worker"))
    container._start_shared_services = AsyncMock()  # noqa: SLF001
    container.start_worker = AsyncMock()
    container._backfill_published_dates = AsyncMock()  # noqa: SLF001

    with patch("ytsummariser.api.container.asyncio.create_task") as create_task:
        await container.start_services()

    container._start_shared_services.assert_awaited_once()  # noqa: SLF001
    container.start_worker.assert_awaited_once()
    create_task.assert_called_once()


@pytest.mark.asyncio
async def test_all_mode_starts_worker_loop():
    container = _minimal_container(Settings(gemini_api_key="test", run_mode="all"))
    container._start_shared_services = AsyncMock()  # noqa: SLF001
    container.start_worker = AsyncMock()
    container._backfill_published_dates = AsyncMock()  # noqa: SLF001

    with patch("ytsummariser.api.container.asyncio.create_task"):
        await container.start_services()

    container.start_worker.assert_awaited_once()


def _minimal_container(settings: Settings) -> AppContainer:
    return AppContainer(
        settings=settings,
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
        poll_channels=None,  # type: ignore[arg-type]
    )
