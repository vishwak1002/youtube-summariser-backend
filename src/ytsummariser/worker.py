"""24/7 background worker: channel RSS polling and summarization job processing."""

from __future__ import annotations

import asyncio
import logging
import signal

from ytsummariser.api.container import AppContainer
from ytsummariser.adapters.sqlite_db import database_description
from ytsummariser.config import Settings, get_settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def run_worker(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if settings.run_mode not in ("worker", "all"):
        logger.warning(
            "run_mode=%s — worker process expects run_mode worker or all; forcing worker behavior",
            settings.run_mode,
        )

    logger.info("Using database: %s", database_description(settings))
    container = AppContainer.create(settings)
    await container.start_services()

    stop = asyncio.Event()

    def _request_stop(*_args: object) -> None:
        logger.info("Shutdown requested")
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:
            signal.signal(sig, lambda *_: _request_stop())

    logger.info("Worker running — channel poll + job processing active")
    await stop.wait()
    await container.stop_services()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
