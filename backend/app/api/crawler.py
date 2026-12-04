from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    CooldownStatusOut,
    CrawlerStatusResponse,
    CrawlerTriggerResponse,
    CrawlRunOut,
)
from app.core.config import settings
from app.db.models import CrawlRun
from app.db.session import get_db
from app.services.orchestrator import (
    CrawlAlreadyRunningError,
    CrawlCooldownError,
    CrawlOrchestrator,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/crawler", tags=["crawler"])

SSE_HEARTBEAT_SECONDS = 15.0


def _get_orchestrator(request: Request) -> CrawlOrchestrator:
    orchestrator = getattr(request.app.state, "orchestrator", None)
    if orchestrator is None:
        raise HTTPException(status_code=503, detail="Crawl orchestrator is not initialized")
    return orchestrator


def _get_next_scheduled_run_at(request: Request) -> datetime | None:
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        return None
    job = scheduler.get_job("hourly_crawl")
    if job is None:
        return None
    return job.next_run_time


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event_name}\ndata: {payload}\n\n"


@router.get("/status", response_model=CrawlerStatusResponse)
async def get_crawler_status(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> CrawlerStatusResponse:
    orchestrator = _get_orchestrator(request)
    snapshot = orchestrator.monitor.snapshot()

    runs_stmt = (
        select(CrawlRun)
        .order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc())
        .limit(10)
    )
    recent_runs = list((await db.execute(runs_stmt)).scalars().all())
    retry_after = await orchestrator.get_cooldown_remaining_seconds()

    return CrawlerStatusResponse(
        monitor=snapshot,
        recent_runs=[CrawlRunOut.model_validate(run) for run in recent_runs],
        cooldown=CooldownStatusOut(active=retry_after > 0, retry_after_seconds=retry_after),
        next_scheduled_run_at=_get_next_scheduled_run_at(request),
    )


@router.post(
    "/run",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CrawlerTriggerResponse,
)
async def trigger_crawl(
    request: Request,
    limit: int | None = Query(default=None, ge=1),
    db: AsyncSession = Depends(get_db),
) -> CrawlerTriggerResponse:
    orchestrator = _get_orchestrator(request)
    effective_limit = (
        min(limit, max(1, settings.BATCH_SIZE))
        if limit is not None
        else max(1, settings.BATCH_SIZE)
    )

    # Synchronous check-and-reserve before any await to prevent double-click race conditions.
    existing_task: asyncio.Task[Any] | None = getattr(request.app.state, "crawl_task", None)
    if (
        getattr(request.app.state, "crawl_reserved", False)
        or orchestrator.is_running
        or (existing_task is not None and not existing_task.done())
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A crawl run is already in progress.",
        )

    request.app.state.crawl_reserved = True
    try:
        active_id = (
            await db.execute(select(CrawlRun.id).where(CrawlRun.status == "running").limit(1))
        ).scalar_one_or_none()
        if active_id is not None:
            # Auto-recover if a crashed process left a stale 'running' row past the timeout.
            await orchestrator.reset_stale_runs()
            active_id = (
                await db.execute(select(CrawlRun.id).where(CrawlRun.status == "running").limit(1))
            ).scalar_one_or_none()
        if active_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Crawl run #{active_id} is already running.",
            )

        retry_after = await orchestrator.get_cooldown_remaining_seconds()
        if retry_after > 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Manual crawl cooldown active. Retry in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )

        async def _run_background() -> None:
            try:
                await orchestrator.run_crawl(trigger="manual", limit=effective_limit)
            except (CrawlAlreadyRunningError, CrawlCooldownError) as exc:
                logger.info("Background manual crawl skipped: %s", exc)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Background crawl task failed")
            finally:
                request.app.state.crawl_reserved = False
                if getattr(request.app.state, "crawl_task", None) is asyncio.current_task():
                    request.app.state.crawl_task = None

        request.app.state.crawl_task = asyncio.create_task(_run_background())
    except Exception:
        request.app.state.crawl_reserved = False
        raise

    return CrawlerTriggerResponse(
        status="accepted",
        message="Crawl started in background.",
        limit=effective_limit,
    )


@router.get("/events")
async def stream_crawler_events(request: Request) -> StreamingResponse:
    orchestrator = _get_orchestrator(request)
    heartbeat_seconds = float(
        getattr(request.app.state, "sse_heartbeat_seconds", SSE_HEARTBEAT_SECONDS)
    )
    max_events: int | None = getattr(request.app.state, "sse_max_events", None)
    max_heartbeats: int | None = getattr(request.app.state, "sse_max_heartbeats", None)

    async def _event_stream() -> AsyncIterator[str]:
        sent = 0
        heartbeats = 0
        try:
            async with orchestrator.monitor.subscription() as (snapshot, queue):
                if await request.is_disconnected():
                    return
                yield _format_sse("snapshot", snapshot.model_dump(mode="json"))
                sent += 1
                if max_events is not None and sent >= max_events:
                    return

                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    except TimeoutError:
                        if await request.is_disconnected():
                            break
                        yield ": ping\n\n"
                        heartbeats += 1
                        if max_heartbeats is not None and heartbeats >= max_heartbeats:
                            return
                        continue
                    if await request.is_disconnected():
                        break
                    yield _format_sse(event.event, event.data)
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        return
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
