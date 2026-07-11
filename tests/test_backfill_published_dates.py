from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from ytsummariser.api.container import AppContainer


@pytest.mark.asyncio
async def test_backfill_published_dates_updates_missing_rows() -> None:
    container = AsyncMock(spec=AppContainer)
    container.summaries = AsyncMock()
    container.transcript = AsyncMock()
    container.summaries.list_videos_missing_published_at = AsyncMock(
        side_effect=[
            [("vid1", "https://youtu.be/vid1"), ("vid2", "https://youtu.be/vid2")],
            [],
        ]
    )
    container.summaries.count_videos_missing_published_at = AsyncMock(return_value=0)
    container.transcript.fetch_metadata = AsyncMock(
        side_effect=[
            {"timestamp": 1_751_520_000},
            {"upload_date": "20250703"},
        ]
    )
    container.summaries.patch_published_at = AsyncMock()

    result = await AppContainer.backfill_published_dates(container, batch_size=50)

    assert result["updated"] == 2
    assert result["remaining"] == 0
    assert container.summaries.patch_published_at.await_count == 2


@pytest.mark.asyncio
async def test_backfill_stops_when_metadata_has_no_publish_date() -> None:
    container = AsyncMock(spec=AppContainer)
    container.summaries = AsyncMock()
    container.transcript = AsyncMock()
    container.summaries.list_videos_missing_published_at = AsyncMock(
        return_value=[("vid1", "https://youtu.be/vid1")]
    )
    container.summaries.count_videos_missing_published_at = AsyncMock(return_value=1)
    container.transcript.fetch_metadata = AsyncMock(return_value={})

    result = await AppContainer.backfill_published_dates(container)

    assert result["updated"] == 0
    assert result["skipped"] == 1
    assert result["remaining"] == 1
    container.summaries.patch_published_at.assert_not_awaited()
