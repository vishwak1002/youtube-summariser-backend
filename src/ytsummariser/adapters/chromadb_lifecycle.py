from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class ChromaDBLifecycle:
    """Spawn ChromaDB sidecar via `chroma run` (or chromadb CLI)."""

    def __init__(self, data_path: Path, host: str = "127.0.0.1", port: int = 8000) -> None:
        self._data_path = data_path
        self._host = host
        self._port = port
        self._process: subprocess.Popen | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    async def start(self) -> bool:
        if await self._ping():
            logger.info("ChromaDB already reachable at %s", self.base_url)
            return True
        cmd = self._resolve_command()
        if not cmd:
            logger.warning("ChromaDB CLI not found — semantic search disabled")
            return False
        self._data_path.mkdir(parents=True, exist_ok=True)
        self._process = subprocess.Popen(
            [*cmd, "run", "--path", str(self._data_path), "--host", self._host, "--port", str(self._port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            if await self._ping():
                logger.info("ChromaDB started at %s", self.base_url)
                return True
            await asyncio.sleep(0.5)
        logger.warning("ChromaDB failed to start")
        return False

    async def stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None

    async def _ping(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{self.base_url}/api/v2/heartbeat")
                return r.status_code == 200
        except Exception:
            return False

    def _resolve_command(self) -> list[str] | None:
        if shutil.which("chroma"):
            return ["chroma"]
        # chromadb package installs chroma on PATH in venv
        for name in ("chromadb",):
            if shutil.which(name):
                return [name]
        return None
