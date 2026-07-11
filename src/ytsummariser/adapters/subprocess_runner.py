from __future__ import annotations

import asyncio
import json
import subprocess
from collections.abc import Callable
from typing import Any


async def run_subprocess(
    cmd: list[str],
    *,
    timeout_sec: float | None = None,
) -> tuple[int, str, str]:
    """Run a blocking subprocess off the asyncio event loop."""

    def _run() -> tuple[int, str, str]:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr

    return await asyncio.to_thread(_run)


async def run_subprocess_json(cmd: list[str], *, timeout_sec: float | None = None) -> Any:
    code, stdout, stderr = await run_subprocess(cmd, timeout_sec=timeout_sec)
    if code != 0:
        raise RuntimeError(stderr.strip() or f"Command failed: {' '.join(cmd)}")
    return json.loads(stdout)
