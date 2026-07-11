from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

SummarySort = Literal["published_at_desc", "published_at_asc"]
DatePreset = Literal["all", "7d", "30d", "90d"]

VALID_DATE_PRESETS: frozenset[str] = frozenset({"all", "7d", "30d", "90d"})
VALID_SORT_VALUES: frozenset[str] = frozenset({"published_at_desc", "published_at_asc"})


@dataclass(frozen=True)
class SummaryListQuery:
    limit: int = 50
    offset: int = 0
    channel_ids: tuple[str, ...] = ()
    summarized_since: datetime | None = None
    published_since: datetime | None = None
    sort: SummarySort = "published_at_desc"


def preset_to_since(preset: DatePreset) -> datetime | None:
    if preset == "all":
        return None
    days = {"7d": 7, "30d": 30, "90d": 90}[preset]
    start_of_today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return start_of_today - timedelta(days=days)


def build_summary_list_query(
    *,
    limit: int = 50,
    offset: int = 0,
    channel_ids: list[str] | None = None,
    summarized_preset: str = "all",
    published_preset: str = "all",
    sort: str = "published_at_desc",
) -> SummaryListQuery:
    if summarized_preset not in VALID_DATE_PRESETS:
        raise ValueError(f"Invalid summarized_preset: {summarized_preset}")
    if published_preset not in VALID_DATE_PRESETS:
        raise ValueError(f"Invalid published_preset: {published_preset}")
    if sort not in VALID_SORT_VALUES:
        raise ValueError(f"Invalid sort: {sort}")

    unique_channels = tuple(dict.fromkeys(channel_ids or ()))
    return SummaryListQuery(
        limit=limit,
        offset=offset,
        channel_ids=unique_channels,
        summarized_since=preset_to_since(summarized_preset),  # type: ignore[arg-type]
        published_since=preset_to_since(published_preset),  # type: ignore[arg-type]
        sort=sort,  # type: ignore[arg-type]
    )


def build_filter_clauses(query: SummaryListQuery) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []

    if query.channel_ids:
        placeholders = ", ".join("?" for _ in query.channel_ids)
        clauses.append(f"v.channel_id IN ({placeholders})")
        params.extend(query.channel_ids)

    if query.summarized_since is not None:
        iso = query.summarized_since.replace(microsecond=0).isoformat() + "Z"
        clauses.append("s.created_at >= ?")
        params.append(iso)

    if query.published_since is not None:
        iso = query.published_since.replace(microsecond=0).isoformat() + "Z"
        clauses.append("v.published_at >= ? AND v.published_at IS NOT NULL")
        params.append(iso)

    if not clauses:
        return "", params
    return " AND " + " AND ".join(clauses), params


def build_order_clause(query: SummaryListQuery) -> str:
    direction = "DESC" if query.sort == "published_at_desc" else "ASC"
    return f"ORDER BY v.published_at {direction} NULLS LAST, s.created_at DESC"


def item_matches_query(item: dict, query: SummaryListQuery) -> bool:
    if query.channel_ids:
        channel_id = item.get("channel_id")
        if channel_id not in query.channel_ids:
            return False

    if query.summarized_since is not None:
        created_raw = item.get("created_at")
        if not created_raw:
            return False
        created = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00")).replace(tzinfo=None)
        if created < query.summarized_since:
            return False

    if query.published_since is not None:
        published_raw = item.get("published_at")
        if not published_raw:
            return False
        published = datetime.fromisoformat(str(published_raw).replace("Z", "+00:00")).replace(tzinfo=None)
        if published < query.published_since:
            return False

    return True


def sort_summary_items(items: list[dict], sort: SummarySort) -> list[dict]:
    reverse = sort == "published_at_desc"

    def sort_key(item: dict) -> tuple[int, str]:
        published_raw = item.get("published_at")
        if not published_raw:
            # Null publish dates always sort last (matches SQL NULLS LAST).
            return (-1, "") if reverse else (1, "")
        return (0, str(published_raw))

    return sorted(items, key=sort_key, reverse=reverse)


def with_limit(query: SummaryListQuery, limit: int) -> SummaryListQuery:
    return replace(query, limit=limit)
