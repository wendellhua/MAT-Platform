"""FastAPI application factory for MAT-Platform Server (single-process uvicorn)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from mat_server.api import (
    apps,
    artifacts,
    assets,
    auth,
    bugs,
    devices,
    explorations,
    internal,
    logs_api,
    models_api,
    platform,
    projects,
    reports,
    tasks,
    ws,
)
from mat_server.core.config import get_settings
from mat_server.core.errors import register_error_handlers
from mat_server.core.logging import configure_logging
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, init_engine
from mat_server.services.hub import hub
from mat_server.services.scheduler_service import scheduler_manager


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.data_dir_resolved, service_name="server")
    init_engine(settings.aa_db_url)
    await bootstrap_database()
    hub.start_sweeper()
    scheduler_manager.start()
    await scheduler_manager.sync_schedules_from_db()
    try:
        yield
    finally:
        scheduler_manager.shutdown()
        await hub.stop_sweeper()
        await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="MAT-Platform Server",
        version="0.4.3",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)

    app.include_router(auth.router)
    app.include_router(projects.router)
    app.include_router(devices.router)
    app.include_router(apps.router)
    app.include_router(assets.router)
    app.include_router(tasks.router)
    app.include_router(bugs.router)
    app.include_router(models_api.router)
    app.include_router(explorations.router)
    app.include_router(reports.router)
    app.include_router(platform.router)
    app.include_router(logs_api.router)
    app.include_router(artifacts.router)
    app.include_router(internal.router)
    app.include_router(ws.router)

    # Production mode: serve compiled web/dist on single port 8000 if present (PRD 4.2)
    web_dist = Path(__file__).resolve().parents[3] / "web" / "dist"
    if web_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="web")

    return app


app = create_app()
