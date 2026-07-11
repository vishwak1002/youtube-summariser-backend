from __future__ import annotations

from fastapi import HTTPException

from ytsummariser.domain.summary_query import SummaryListQuery, build_summary_list_query


def parse_summary_list_query(
    *,
    limit: int = 50,
    offset: int = 0,
    channel_id: list[str] | None = None,
    summarized_preset: str = "all",
    published_preset: str = "all",
    sort: str = "published_at_desc",
) -> SummaryListQuery:
    try:
        return build_summary_list_query(
            limit=limit,
            offset=offset,
            channel_ids=channel_id,
            summarized_preset=summarized_preset,
            published_preset=published_preset,
            sort=sort,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
