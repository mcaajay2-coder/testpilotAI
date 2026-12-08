"""TestPilot AI FastAPI application."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.models  # noqa: F401  (registers every model with Base.metadata)
from app.api import ai_providers, auth, bugs, projects, reports, sessions, test_cases, websocket
from app.browser.automation import browser_manager
from app.core.config import settings
from app.core.database import Base, engine
from app.services.runner import RUNNER


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Dev convenience: create tables if missing. Production uses `alembic upgrade head`.
    if settings.environment in ("development", "testing"):
        Base.metadata.create_all(bind=engine)
    yield
    RUNNER.shutdown(browser_manager)


app = FastAPI(
    title="TestPilot AI",
    description="Autonomous agentic website testing platform (Phase 1 MVP).",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router_module in (auth, projects, sessions, test_cases, bugs, reports, ai_providers, websocket):
    app.include_router(router_module.router, prefix="/api")


@app.get("/health")
def health():
    return {"status": "healthy", "runner_active": RUNNER.active_count()}
