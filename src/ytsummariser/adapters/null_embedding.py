from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class NullEmbeddingProvider:
    """No-op embedder when cloud provider has no embedding models (e.g. Groq chat-only)."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("Embeddings are not configured")

    async def health_check(self) -> bool:
        return False
