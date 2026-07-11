from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from ytsummariser.api.container import AppContainer
from ytsummariser.api.routes import router
from ytsummariser.adapters.sqlite_db import database_description
from ytsummariser.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Using database: %s", database_description(settings))
    container = AppContainer.create(settings)
    app.state.container = container
    await container.start_services()
    yield
    await container.stop_services()


def create_app() -> FastAPI:
    app = FastAPI(title="YouTube Summariser", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    return app


def main() -> None:
    settings = get_settings()
    if settings.run_mode == "worker":
        logger.error(
            "run_mode=worker — start the background worker with ytsummariser-worker, "
            "or set server.run_mode to api/all for the HTTP server"
        )
        raise SystemExit(1)
    uvicorn.run(
        "ytsummariser.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    main()
