import pytest

from ytsummariser.application.hybrid_search import HybridSearch, _merge_results
from ytsummariser.domain.summary_query import SummaryListQuery


class FakeSummaries:
    async def search(self, query: str, limit: int = 50) -> list[dict]:
        return await self.search_filtered(query, SummaryListQuery(limit=limit))

    async def search_filtered(self, query: str, filters: SummaryListQuery) -> list[dict]:
        return [
            {
                "video_id": "a",
                "title": "Alpha",
                "channel_name": "C",
                "channel_id": "UC1",
                "url": "https://youtu.be/a",
                "heading": "t",
                "summary": "t",
                "bullets": [],
                "created_at": "2026-01-01T00:00:00Z",
                "published_at": "2026-01-01T00:00:00Z",
            }
        ]


class FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3]]

    async def health_check(self) -> bool:
        return True


class FakeStore:
    async def health_check(self) -> bool:
        return True

    async def query(self, embedding, *, limit=10, video_id=None):
        from ytsummariser.domain.chunks import VectorSearchHit

        return [
            VectorSearchHit(
                video_id="b",
                chunk_index=0,
                text="semantic match excerpt",
                timestamp_sec=42,
                score=0.9,
            )
        ]

    async def upsert_chunks(self, chunks, embeddings):
        return None

    async def delete_video(self, video_id):
        return None


class FakeSummariesWithDetail(FakeSummaries):
    async def get_detail(self, video_id: str) -> dict | None:
        if video_id == "b":
            return {
                "video_id": "b",
                "title": "Beta",
                "channel_name": "C",
                "channel_id": "UC1",
                "url": "https://youtu.be/b",
                "heading": "semantic",
                "summary": "semantic",
                "bullets": [],
                "created_at": "2026-01-02T00:00:00Z",
                "published_at": "2026-01-02T00:00:00Z",
            }
        return None


@pytest.mark.asyncio
async def test_hybrid_search_merges_fts_and_semantic():
    hs = HybridSearch(FakeSummariesWithDetail(), FakeEmbedder(), FakeStore())
    result = await hs.search("test query", filters=SummaryListQuery(limit=10))
    assert result["mode"] == "hybrid"
    ids = {item["video_id"] for item in result["items"]}
    assert "a" in ids
    assert "b" in ids


def test_merge_results_deduplicates():
    fts = [{"video_id": "x", "title": "X"}]
    semantic = [{"video_id": "x", "title": "X", "semantic_score": 0.8, "match_excerpt": "ex"}]
    merged = _merge_results(fts, semantic, limit=5)
    assert len(merged) == 1
    assert set(merged[0]["sources"]) == {"fts", "semantic"}
