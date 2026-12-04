from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import crawler_router, games_router
from app.core.config import settings
from app.db.session import AsyncSessionLocal, get_db
from app.services.llm import LLMService
from app.services.metacritic import MetacriticClient
from app.services.monitor import CrawlMonitor
from app.services.orchestrator import CrawlOrchestrator
from app.services.youtube import YouTubeLetsPlayService

logger = logging.getLogger(__name__)


async def _scheduled_crawl_job(app: FastAPI) -> None:
    orchestrator: CrawlOrchestrator = app.state.orchestrator
    if getattr(app.state, "crawl_reserved", False) or orchestrator.is_running:
        return
    await orchestrator.run_crawl(trigger="scheduler")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    metacritic_client = MetacriticClient()
    youtube_service = YouTubeLetsPlayService()
    llm_service = LLMService()
    monitor = CrawlMonitor(worker_count=settings.CRAWLER_WORKERS)
    orchestrator = CrawlOrchestrator(
        session_factory=AsyncSessionLocal,
        metacritic_client=metacritic_client,
        youtube_service=youtube_service,
        llm_service=llm_service,
        monitor=monitor,
    )

    app.state.orchestrator = orchestrator
    app.state.crawl_task = None
    app.state.crawl_reserved = False
    app.state.scheduler = None

    try:
        reset_count = await orchestrator.reset_stale_runs()
        if reset_count:
            logger.warning("Reset %d stale crawl run(s) on startup", reset_count)
    except Exception:
        logger.exception("Failed to reset stale crawl runs on startup")

    scheduler: AsyncIOScheduler | None = None
    if settings.SCHEDULER_ENABLED:
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(
            _scheduled_crawl_job,
            trigger="interval",
            minutes=settings.SCHEDULER_INTERVAL_MINUTES,
            args=[app],
            id="hourly_crawl",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        app.state.scheduler = scheduler

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
            app.state.scheduler = None

        crawl_task: asyncio.Task[object] | None = getattr(app.state, "crawl_task", None)
        if crawl_task is not None and not crawl_task.done():
            crawl_task.cancel()
            with suppress(asyncio.CancelledError):
                await crawl_task
        app.state.crawl_task = None
        app.state.crawl_reserved = False

        await orchestrator.close()


app = FastAPI(
    title="Metacritic AI Tracker",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(games_router)
app.include_router(crawler_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/health")
async def api_health_check(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        ) from exc
    return {"status": "ok", "database": "ok"}
