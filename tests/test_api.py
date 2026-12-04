from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.db.models import CrawlRun, Game, GamePlatform
from app.db.session import get_db
from app.main import app
from app.services.llm import SummaryResult, compute_input_hash
from app.services.metacritic import (
    FinderGameItem,
    FinderPage,
    MetacriticGameDetail,
    MetacriticPlatformScore,
    MetacriticReview,
)
from app.services.orchestrator import CrawlOrchestrator
from app.services.youtube import YouTubeLetsPlayResult


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: Any) -> datetime:
        self.current = self.current + timedelta(**kwargs)
        return self.current


class FakeMetacriticClient:
    def __init__(self, new_releases_items: list[FinderGameItem] | None = None) -> None:
        self.new_releases_items = new_releases_items or []
        self.started_event = asyncio.Event()
        self.release_event: asyncio.Event | None = None

    async def fetch_new_releases(self, limit: int = 20) -> FinderPage:
        items = self.new_releases_items[:limit]
        return FinderPage(
            items=items,
            total_results=len(self.new_releases_items),
            page=1,
            page_size=limit,
            offset=0,
            has_next=False,
        )

    async def fetch_browse_new(self, page: int = 1, page_size: int = 50) -> FinderPage:
        return FinderPage(items=[], total_results=0, page=page, page_size=page_size, has_next=False)

    async def fetch_game_detail(self, slug: str) -> MetacriticGameDetail:
        self.started_event.set()
        if self.release_event is not None:
            await self.release_event.wait()
        return MetacriticGameDetail(
            slug=slug,
            title=slug.replace("-", " ").title(),
            developer="Test Studio",
            description="Test description.",
            genres=["Action"],
            platforms=[
                MetacriticPlatformScore(
                    platform_name="PC",
                    platform_slug="pc",
                    metascore=85,
                    userscore=Decimal("8.3"),
                    is_lead_platform=True,
                )
            ],
            max_metascore=85,
            max_userscore=Decimal("8.3"),
            critic_reviews_count=5,
            user_reviews_count=10,
        )

    async def fetch_critic_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        return [MetacriticReview(quote=f"Great {slug}", score=Decimal("85.0"))]

    async def fetch_user_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        return [MetacriticReview(quote=f"Loved {slug}", score=Decimal("8.3"))]


class FakeYouTubeService:
    async def fetch_game_lets_play(self, game_title: str) -> YouTubeLetsPlayResult:
        return YouTubeLetsPlayResult(
            game_title=game_title,
            status="ok",
            source="yt_dlp",
            video_id="vid-1",
            video_url="https://www.youtube.com/watch?v=vid-1",
            video_title=f"{game_title} Let's Play",
            view_count=5000,
            transcript_text=f"Gameplay transcript for {game_title}.",
        )


class FakeLLMService:
    async def summarize_critic_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        return SummaryResult(
            status="ok",
            likes=["Gameplay"],
            dislikes=["Bugs"],
            summary=f"Critics like {game_title}.",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("critic_reviews", reviews),
        )

    async def summarize_user_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        return SummaryResult(
            status="ok",
            likes=["Atmosphere"],
            dislikes=["Length"],
            summary=f"Users like {game_title}.",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("user_reviews", reviews),
        )

    async def summarize_youtube_transcript(
        self, game_title: str, transcript_text: str | None
    ) -> SummaryResult:
        items = [transcript_text] if transcript_text and transcript_text.strip() else []
        return SummaryResult(
            status="ok",
            likes=["Fun"],
            dislikes=["Tutorial"],
            summary=f"YouTube shows {game_title}.",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("youtube_transcript", items),
        )

    async def create_embedding(self, text: str) -> list[float] | None:
        return [0.1] * 1536


@pytest.fixture
async def api_client(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock]]:
    monkeypatch.setattr(settings, "SCHEDULER_ENABLED", False)

    test_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def _truncate() -> None:
        async with test_engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE crawl_runs, crawl_state, game_platforms, games "
                    "RESTART IDENTITY CASCADE"
                )
            )

    await _truncate()

    clock = FakeClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    mc = FakeMetacriticClient(
        new_releases_items=[FinderGameItem(slug="api-game", title="API Game")]
    )
    orch = CrawlOrchestrator(
        session_factory=session_factory,
        metacritic_client=mc,
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        manual_cooldown_seconds=90,
        now_fn=clock,
    )

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.state.orchestrator = orch
    app.state.crawl_task = None
    app.state.crawl_reserved = False
    app.state.scheduler = None

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            yield client, session_factory, clock
        finally:
            task: asyncio.Task[object] | None = getattr(app.state, "crawl_task", None)
            if task is not None and not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            app.state.crawl_task = None
            app.state.crawl_reserved = False
            app.dependency_overrides.clear()
            await orch.close()
            await _truncate()
            await test_engine.dispose()


async def test_api_health(
    api_client: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock],
) -> None:
    client, _, _ = api_client
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "ok"}


async def test_games_catalog_filters_sorting_nulls_last_and_detail(
    api_client: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock],
) -> None:
    client, session_factory, _ = api_client

    async with session_factory() as s:
        g1 = Game(
            slug="elden-ring",
            title="Elden Ring",
            developer="FromSoftware",
            genres=["Action RPG"],
            description="Dark fantasy RPG.",
            release_date=date(2022, 2, 25),
            max_metascore=96,
            max_userscore=Decimal("8.2"),
            critic_summary={"likes": ["Combat"], "dislikes": ["Hard"], "summary": "Great."},
            critic_summary_status="ok",
            platforms=[
                GamePlatform(
                    platform_name="PC",
                    platform_slug="pc",
                    metascore=94,
                    userscore=Decimal("8.2"),
                ),
                GamePlatform(
                    platform_name="PlayStation 5",
                    platform_slug="playstation-5",
                    metascore=96,
                    userscore=None,  # fallback to max_userscore=8.2 when sorting by userscore
                ),
            ],
        )
        g2 = Game(
            slug="hades-ii",
            title="Hades II",
            developer="Supergiant Games",
            genres=["Roguelike", "Action RPG"],
            description="Mythological roguelike.",
            release_date=date(2025, 9, 25),
            max_metascore=93,
            max_userscore=Decimal("8.9"),
            platforms=[
                GamePlatform(
                    platform_name="PC",
                    platform_slug="pc",
                    metascore=93,
                    userscore=Decimal("8.9"),
                ),
            ],
        )
        g3 = Game(
            slug="tbd-indie",
            title="TBD Indie Quest",
            developer="Indie Dev",
            genres=["Adventure"],
            release_date=None,
            max_metascore=None,
            max_userscore=None,
            platforms=[
                GamePlatform(
                    platform_name="PlayStation 5",
                    platform_slug="playstation-5",
                    metascore=None,
                    userscore=None,
                ),
            ],
        )
        s.add_all([g1, g2, g3])
        await s.commit()

    # Platforms endpoint
    plat_resp = await client.get("/api/platforms")
    assert plat_resp.status_code == 200
    plats = {p["platform_slug"]: p for p in plat_resp.json()}
    assert plats["pc"]["games_count"] == 2
    assert plats["playstation-5"]["games_count"] == 2

    # Default sort (metascore desc, NULLS LAST)
    resp_desc = await client.get("/api/games")
    assert resp_desc.status_code == 200
    data_desc = resp_desc.json()
    assert data_desc["total"] == 3
    assert [item["slug"] for item in data_desc["items"]] == ["elden-ring", "hades-ii", "tbd-indie"]

    # Asc sort (metascore asc, NULLS LAST -> tbd-indie still last!)
    resp_asc = await client.get("/api/games", params={"sort_by": "metascore", "sort_order": "asc"})
    assert resp_asc.status_code == 200
    assert [item["slug"] for item in resp_asc.json()["items"]] == [
        "hades-ii",
        "elden-ring",
        "tbd-indie",
    ]

    # Filter by platform=pc + sort by userscore desc -> hades-ii (8.9) ahead of elden-ring (8.2)
    resp_pc = await client.get(
        "/api/games",
        params={"platform": "pc", "sort_by": "userscore", "sort_order": "desc"},
    )
    assert resp_pc.status_code == 200
    assert [item["slug"] for item in resp_pc.json()["items"]] == ["hades-ii", "elden-ring"]

    # Filter by platform=playstation-5 + sort by userscore desc -> coalesce uses max_userscore (8.2)
    # ahead of tbd-indie (None, NULLS LAST)
    resp_ps5 = await client.get(
        "/api/games",
        params={"platform": "playstation-5", "sort_by": "userscore", "sort_order": "desc"},
    )
    assert [item["slug"] for item in resp_ps5.json()["items"]] == ["elden-ring", "tbd-indie"]

    # Search by title
    resp_search = await client.get("/api/games", params={"q": "hades"})
    assert resp_search.status_code == 200
    assert [item["slug"] for item in resp_search.json()["items"]] == ["hades-ii"]

    # Pagination
    resp_page = await client.get("/api/games", params={"page": 2, "page_size": 2})
    assert resp_page.status_code == 200
    assert len(resp_page.json()["items"]) == 1
    assert resp_page.json()["total"] == 3

    # Detail endpoint + similar games + 404
    detail_resp = await client.get("/api/games/elden-ring")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["slug"] == "elden-ring"
    assert detail["critic_summary"]["summary"] == "Great."
    assert len(detail["platforms"]) == 2
    assert len(detail["similar_games"]) >= 1

    not_found = await client.get("/api/games/non-existent-slug")
    assert not_found.status_code == 404


async def test_crawler_run_double_click_409_and_cooldown_429(
    api_client: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock],
) -> None:
    client, session_factory, clock = api_client

    # Slow down Metacritic detail so background task stays active during concurrent double-click.
    mc = FakeMetacriticClient(
        new_releases_items=[FinderGameItem(slug="slow-game", title="Slow Game")],
    )
    mc.release_event = asyncio.Event()
    orch = CrawlOrchestrator(
        session_factory=session_factory,
        metacritic_client=mc,
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        manual_cooldown_seconds=90,
        now_fn=clock,
    )
    app.state.orchestrator = orch

    # Simultaneous double-click: one gets 202, the other immediately gets 409.
    r1, r2 = await asyncio.gather(
        client.post("/api/crawler/run?limit=999"),
        client.post("/api/crawler/run?limit=999"),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [202, 409]
    accepted = r1 if r1.status_code == 202 else r2
    assert accepted.json()["limit"] == settings.BATCH_SIZE  # capped by BATCH_SIZE

    # Wait for background crawl to finish.
    await mc.started_event.wait()
    mc.release_event.set()
    task = app.state.crawl_task
    if task is not None:
        await task

    # Status endpoint shows completed run + active cooldown.
    status_resp = await client.get("/api/crawler/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["cooldown"]["active"] is True
    assert status_data["cooldown"]["retry_after_seconds"] > 0
    assert len(status_data["recent_runs"]) == 1
    assert status_data["recent_runs"][0]["status"] == "completed"

    # Retry within cooldown -> 429 with Retry-After header.
    clock.advance(seconds=20)
    resp_429 = await client.post("/api/crawler/run")
    assert resp_429.status_code == 429
    assert int(resp_429.headers["Retry-After"]) > 0

    # After cooldown expires -> 202 Accepted again.
    clock.advance(seconds=71)
    resp_ok = await client.post("/api/crawler/run?limit=1")
    assert resp_ok.status_code == 202
    assert resp_ok.json()["limit"] == 1
    if app.state.crawl_task is not None:
        await app.state.crawl_task


async def test_crawler_status_recent_runs_limit_10(
    api_client: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock],
) -> None:
    client, session_factory, clock = api_client
    async with session_factory() as s:
        for i in range(12):
            s.add(
                CrawlRun(
                    status="completed",
                    trigger="scheduler",
                    mode="new_releases",
                    started_at=clock() - timedelta(minutes=12 - i),
                    finished_at=clock() - timedelta(minutes=12 - i),
                )
            )
        await s.commit()

    resp = await client.get("/api/crawler/status")
    assert resp.status_code == 200
    assert len(resp.json()["recent_runs"]) == 10


async def test_crawler_sse_events_initial_snapshot_and_logs(
    api_client: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeClock],
) -> None:
    client, _, _ = api_client
    orch: CrawlOrchestrator = app.state.orchestrator
    orch.monitor.log("info", "Bootstrapped SSE test log")
    app.state.sse_heartbeat_seconds = 0.5
    app.state.sse_max_events = 1

    try:
        async with client.stream("GET", "/api/crawler/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            assert response.headers["cache-control"] == "no-cache"
            assert response.headers["x-accel-buffering"] == "no"

            event_name: str | None = None
            event_data: dict[str, object] | None = None
            async for line in response.aiter_lines():
                if line.startswith("event: "):
                    event_name = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    event_data = json.loads(line.removeprefix("data: "))
                elif line == "" and event_name is not None:
                    break

            assert event_name == "snapshot"
            assert event_data is not None
            assert len(event_data["workers"]) == settings.CRAWLER_WORKERS
            assert event_data["logs"][-1]["message"] == "Bootstrapped SSE test log"
    finally:
        app.state.sse_max_events = None

    assert orch.monitor.subscriber_count == 0
