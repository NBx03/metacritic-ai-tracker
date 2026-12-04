from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

WorkerState = Literal["idle", "working"]
LogLevel = Literal["info", "warning", "error"]
MonitorEventType = Literal[
    "snapshot",
    "run_started",
    "run_finished",
    "worker_updated",
    "counters_updated",
    "log",
]

DEFAULT_MAX_LOGS = 50
DEFAULT_SUBSCRIBER_QUEUE_SIZE = 100


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WorkerSlotStatus(BaseModel):
    slot: str
    state: WorkerState = "idle"
    game_slug: str | None = None
    game_title: str | None = None
    stage: str | None = None
    updated_at: datetime


class CrawlCounters(BaseModel):
    discovered: int = 0
    queued: int = 0
    processed: int = 0
    failed: int = 0
    llm_cache_hits: int = 0
    llm_calls: int = 0
    youtube_skipped: int = 0
    youtube_fetched: int = 0
    embeddings_updated: int = 0


class MonitorLogEntry(BaseModel):
    id: int
    timestamp: datetime
    level: LogLevel
    message: str
    slot: str | None = None
    game_slug: str | None = None
    stage: str | None = None


class CrawlMonitorSnapshot(BaseModel):
    is_running: bool = False
    run_id: int | None = None
    trigger: str | None = None
    mode: str | None = None
    crawl_date: date | None = None
    current_page: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_status: str | None = None
    last_error: str | None = None
    counters: CrawlCounters = Field(default_factory=CrawlCounters)
    workers: list[WorkerSlotStatus] = Field(default_factory=list)
    logs: list[MonitorLogEntry] = Field(default_factory=list)


class MonitorEvent(BaseModel):
    event: MonitorEventType
    data: dict[str, Any]
    timestamp: datetime


class CrawlMonitor:
    """In-memory crawl progress monitor with worker slots, ring-buffer logs, and SSE pub/sub."""

    def __init__(
        self,
        *,
        worker_count: int = 2,
        max_logs: int = DEFAULT_MAX_LOGS,
        subscriber_queue_size: int = DEFAULT_SUBSCRIBER_QUEUE_SIZE,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._now = now_fn or _utc_now
        self._max_logs = max(1, max_logs)
        self._subscriber_queue_size = max(1, subscriber_queue_size)

        self._is_running: bool = False
        self._run_id: int | None = None
        self._trigger: str | None = None
        self._mode: str | None = None
        self._crawl_date: date | None = None
        self._current_page: int = 0
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._last_status: str | None = None
        self._last_error: str | None = None

        self._counters = CrawlCounters()
        self._workers: dict[str, WorkerSlotStatus] = {}
        self._logs: deque[MonitorLogEntry] = deque(maxlen=self._max_logs)
        self._log_seq: int = 0
        self._subscribers: set[asyncio.Queue[MonitorEvent]] = set()
        self._run_monotonic_start: float | None = None
        self._last_event_ts: datetime | None = None

        self.ensure_workers(worker_count)

    def _monotonic_now(self) -> datetime:
        """Return wall-clock UTC time guarded against backward NTP/VM clock jumps."""
        now = self._now()
        if (
            self._started_at is not None
            and self._run_monotonic_start is not None
            and now < self._started_at
        ):
            elapsed = max(0.0, time.monotonic() - self._run_monotonic_start)
            now = self._started_at + timedelta(seconds=elapsed)
        if self._last_event_ts is not None and now < self._last_event_ts:
            now = self._last_event_ts
        self._last_event_ts = now
        return now

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def ensure_workers(self, worker_count: int) -> None:
        count = max(1, worker_count)
        now = self._now()
        for idx in range(1, count + 1):
            slot = f"worker-{idx}"
            if slot not in self._workers:
                self._workers[slot] = WorkerSlotStatus(slot=slot, state="idle", updated_at=now)

    def _ordered_workers(self) -> list[WorkerSlotStatus]:
        def _sort_key(slot_name: str) -> tuple[int, str]:
            if slot_name.startswith("worker-"):
                suffix = slot_name.removeprefix("worker-")
                if suffix.isdigit():
                    return (0, f"{int(suffix):06d}")
            return (1, slot_name)

        return [
            self._workers[name].model_copy()
            for name in sorted(self._workers.keys(), key=_sort_key)
        ]

    def _publish(self, event_type: MonitorEventType, data: dict[str, Any]) -> None:
        if not self._subscribers:
            return
        event = MonitorEvent(event=event_type, data=data, timestamp=self._now())
        for queue in list(self._subscribers):
            if queue.full():
                with suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with suppress(asyncio.QueueFull):  # pragma: no cover - defensive
                queue.put_nowait(event)

    def snapshot(self) -> CrawlMonitorSnapshot:
        return CrawlMonitorSnapshot(
            is_running=self._is_running,
            run_id=self._run_id,
            trigger=self._trigger,
            mode=self._mode,
            crawl_date=self._crawl_date,
            current_page=self._current_page,
            started_at=self._started_at,
            finished_at=self._finished_at,
            last_status=self._last_status,
            last_error=self._last_error,
            counters=self._counters.model_copy(),
            workers=self._ordered_workers(),
            logs=[entry.model_copy() for entry in self._logs],
        )

    def subscribe(self) -> tuple[CrawlMonitorSnapshot, asyncio.Queue[MonitorEvent]]:
        queue: asyncio.Queue[MonitorEvent] = asyncio.Queue(maxsize=self._subscriber_queue_size)
        self._subscribers.add(queue)
        return self.snapshot(), queue

    def unsubscribe(self, queue: asyncio.Queue[MonitorEvent]) -> None:
        self._subscribers.discard(queue)

    @asynccontextmanager
    async def subscription(
        self,
    ) -> AsyncIterator[tuple[CrawlMonitorSnapshot, asyncio.Queue[MonitorEvent]]]:
        snap, queue = self.subscribe()
        try:
            yield snap, queue
        finally:
            self.unsubscribe(queue)

    def start_run(
        self,
        *,
        run_id: int | None,
        trigger: str,
        mode: str | None = None,
        crawl_date: date | None = None,
        current_page: int = 0,
    ) -> None:
        now = self._now()
        self._is_running = True
        self._run_id = run_id
        self._trigger = trigger
        self._mode = mode
        self._crawl_date = crawl_date
        self._current_page = current_page
        self._started_at = now
        self._run_monotonic_start = time.monotonic()
        self._last_event_ts = now
        self._finished_at = None
        self._last_status = "running"
        self._last_error = None
        self._counters = CrawlCounters()

        for slot in list(self._workers.keys()):
            self._workers[slot] = WorkerSlotStatus(slot=slot, state="idle", updated_at=now)

        self._publish("run_started", self.snapshot().model_dump(mode="json"))

    def update_run_progress(
        self,
        *,
        mode: str | None = None,
        current_page: int | None = None,
        discovered: int | None = None,
        queued: int | None = None,
    ) -> None:
        if mode is not None:
            self._mode = mode
        if current_page is not None:
            self._current_page = current_page
        if discovered is not None:
            self._counters.discovered = discovered
        if queued is not None:
            self._counters.queued = queued

        self._publish(
            "counters_updated",
            {
                "mode": self._mode,
                "current_page": self._current_page,
                "counters": self._counters.model_dump(mode="json"),
            },
        )

    def finish_run(self, status: str, *, error_message: str | None = None) -> None:
        now = self._monotonic_now()
        self._is_running = False
        self._finished_at = now
        self._run_monotonic_start = None
        self._last_status = status
        self._last_error = error_message

        for slot in list(self._workers.keys()):
            self._workers[slot] = WorkerSlotStatus(slot=slot, state="idle", updated_at=now)

        self._publish("run_finished", self.snapshot().model_dump(mode="json"))

    def set_worker(
        self,
        slot: str,
        state: WorkerState,
        *,
        game_slug: str | None = None,
        game_title: str | None = None,
        stage: str | None = None,
    ) -> None:
        status = WorkerSlotStatus(
            slot=slot,
            state=state,
            game_slug=game_slug if state == "working" else None,
            game_title=game_title if state == "working" else None,
            stage=stage if state == "working" else None,
            updated_at=self._monotonic_now(),
        )
        self._workers[slot] = status
        self._publish("worker_updated", status.model_dump(mode="json"))

    def reset_worker(self, slot: str) -> None:
        self.set_worker(slot, "idle")

    def increment(self, **deltas: int) -> None:
        changed = False
        for field_name, delta in deltas.items():
            if not delta:
                continue
            if hasattr(self._counters, field_name):
                current = getattr(self._counters, field_name)
                setattr(self._counters, field_name, current + int(delta))
                changed = True
        if changed:
            self._publish(
                "counters_updated",
                {
                    "mode": self._mode,
                    "current_page": self._current_page,
                    "counters": self._counters.model_dump(mode="json"),
                },
            )

    def log(
        self,
        level: LogLevel,
        message: str,
        *,
        slot: str | None = None,
        game_slug: str | None = None,
        stage: str | None = None,
    ) -> MonitorLogEntry:
        self._log_seq += 1
        entry = MonitorLogEntry(
            id=self._log_seq,
            timestamp=self._monotonic_now(),
            level=level,
            message=message,
            slot=slot,
            game_slug=game_slug,
            stage=stage,
        )
        self._logs.append(entry)
        self._publish("log", entry.model_dump(mode="json"))

        py_level = {
            "info": logging.INFO,
            "warning": logging.WARNING,
            "error": logging.ERROR,
        }[level]
        logger.log(py_level, "[%s] %s", slot or "orchestrator", message)
        return entry
