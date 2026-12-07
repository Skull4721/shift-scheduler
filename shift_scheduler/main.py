"""FastAPI application factory. Run with ``uvicorn shift_scheduler.main:app``."""

from __future__ import annotations

import logging
from concurrent.futures import Executor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api import router
from .config import Settings, get_settings
from .db import Database
from .jobs import JobRunner


def create_app(settings: Settings | None = None, executor: Executor | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.create_all()
        yield
        app.state.jobs.shutdown()
        db.engine.dispose()

    app = FastAPI(
        title="Shift Scheduler",
        version="1.0.0",
        description="Builds fair, rule-abiding weekly staff schedules with CP-SAT and explains infeasible weeks.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.jobs = JobRunner(db, executor)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.include_router(router)

    dist = Path(settings.frontend_dist)
    if (dist / "index.html").exists():  # pragma: no cover - only after `npm run build`
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
