from __future__ import annotations

import logging

from dataclasses import replace

from ytsummariser.domain.ports import EmbeddingProvider, EmbeddingStore, SummaryRepository
from ytsummariser.domain.summary_query import (
    SummaryListQuery,
    item_matches_query,
    sort_summary_items,
    with_limit,
)

logger = logging.getLogger(__name__)


class HybridSearch:
    def __init__(
        self,
        summaries: SummaryRepository,
        embedder: EmbeddingProvider,
        store: EmbeddingStore,
    ) -> None:
        self._summaries = summaries
        self._embedder = embedder
        self._store = store

    async def search(self, query: str, filters: SummaryListQuery | None = None) -> dict:
        list_query = filters or SummaryListQuery()
        window_end = list_query.offset + list_query.limit
        fetch_limit = max(window_end * 3, window_end)
        fts_query = with_limit(list_query, fetch_limit)
        fts_query = replace(fts_query, offset=0)

        fts_items = await self._summaries.search_filtered(query, fts_query)
        semantic_items: list[dict] = []
        mode = "hybrid"
        embed_ok = await self._embedder.health_check()
        store_ok = await self._store.health_check()

        if embed_ok and store_ok:
            try:
                vec = (await self._embedder.embed([query]))[0]
                hits = await self._store.query(vec, limit=fetch_limit)
                seen: set[str] = set()
                for hit in hits:
                    if hit.video_id in seen:
                        continue
                    seen.add(hit.video_id)
                    detail = await self._summaries.get_detail(hit.video_id)
                    if not detail or not item_matches_query(detail, list_query):
                        continue
                    detail = dict(detail)
                    detail["semantic_score"] = round(hit.score, 4)
                    detail["match_excerpt"] = hit.text[:240]
                    semantic_items.append(detail)
            except Exception as exc:
                logger.warning("Semantic search failed: %s", exc)
                mode = "fts_only"
        else:
            mode = "fts_only"

        merged = _merge_results(fts_items, semantic_items, limit=fetch_limit)
        sorted_items = sort_summary_items(merged, list_query.sort)
        page = sorted_items[list_query.offset : window_end]
        return {"items": page, "query": query, "mode": mode}


def _merge_results(fts: list[dict], semantic: list[dict], limit: int) -> list[dict]:
    by_id: dict[str, dict] = {}
    for item in fts:
        vid = item["video_id"]
        entry = dict(item)
        entry["sources"] = ["fts"]
        by_id[vid] = entry
    for item in semantic:
        vid = item["video_id"]
        if vid in by_id:
            by_id[vid]["sources"] = list(set(by_id[vid].get("sources", []) + ["semantic"]))
            by_id[vid]["semantic_score"] = item.get("semantic_score")
            by_id[vid]["match_excerpt"] = item.get("match_excerpt")
        else:
            entry = dict(item)
            entry["sources"] = ["semantic"]
            by_id[vid] = entry
    results = list(by_id.values())
    return results[:limit]
