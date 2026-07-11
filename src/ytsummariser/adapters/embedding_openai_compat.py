from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx
from openai import AsyncOpenAI

from ytsummariser.adapters.http_client import make_async_http_client

logger = logging.getLogger(__name__)


class OpenAICompatEmbeddingProvider:
    """Embeddings via any OpenAI-compatible /v1/embeddings endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        *,
        timeout_sec: float = 60.0,
        ssl_verify: bool = True,
        ca_bundle_path: Path | None = None,
    ) -> None:
        http_client = make_async_http_client(
            timeout_sec=timeout_sec,
            ssl_verify=ssl_verify,
            ca_bundle_path=ca_bundle_path,
        )
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key, http_client=http_client)
        self._model = model
        self._model_available: bool | None = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not await self.health_check():
            raise RuntimeError(f"Embedding model {self._model!r} is not available")
        response = await self._client.embeddings.create(model=self._model, input=texts)
        return [item.embedding for item in response.data]

    async def health_check(self) -> bool:
        if self._model_available is False:
            return False
        try:
            if self._model_available is None:
                models = await self._client.models.list()
                ids = {m.id for m in models.data}
                if self._model not in ids:
                    logger.warning(
                        "Embedding model %r not offered by provider (available: %s)",
                        self._model,
                        ", ".join(sorted(ids)[:8]) + ("…" if len(ids) > 8 else ""),
                    )
                    self._model_available = False
                    return False
                self._model_available = True
            await self._client.embeddings.create(model=self._model, input="ping")
            return True
        except Exception as exc:
            logger.debug("Embedding health check failed: %s", exc)
            self._model_available = False
            return False


async def provider_offers_embeddings(
    *,
    base_url: str,
    api_key: str,
    model: str,
    ssl_verify: bool = True,
    ca_bundle_path: Path | None = None,
) -> bool:
    if not api_key:
        return False
    http_client = make_async_http_client(
        timeout_sec=30.0,
        ssl_verify=ssl_verify,
        ca_bundle_path=ca_bundle_path,
    )
    client = AsyncOpenAI(base_url=base_url, api_key=api_key, http_client=http_client)
    try:
        models = await client.models.list()
        ids = {m.id for m in models.data}
        if model in ids:
            return True
        return any(re.search(r"embed", mid, re.I) for mid in ids)
    except Exception as exc:
        logger.debug("Could not list provider models for embedding probe: %s", exc)
        return False
    finally:
        await http_client.aclose()
