from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.db.models import CrawlRun, CrawlState, Game
from app.services.llm import SummaryResult, compute_input_hash
from app.services.metacritic import (
    FinderGameItem,
    FinderPage,
    MetacriticClientError,
    MetacriticGameDetail,
    MetacriticPlatformScore,
    MetacriticReview,
)
from app.services.orchestrator import (
    CrawlAlreadyRunningError,
    CrawlCooldownError,
    CrawlOrchestrator,
)
from app.services.similarity import build_game_embedding_profile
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
    def __init__(
        self,
        *,
        new_releases_items: list[FinderGameItem] | None = None,
        browse_pages: dict[int, FinderPage] | None = None,
        details: dict[str, MetacriticGameDetail] | None = None,
        critic_reviews: dict[str, list[MetacriticReview]] | None = None,
        user_reviews: dict[str, list[MetacriticReview]] | None = None,
        fail_detail_slugs: set[str] | None = None,
        fail_reviews_slugs: set[str] | None = None,
        detail_delay_seconds: float = 0.0,
    ) -> None:
        self.new_releases_items = new_releases_items if new_releases_items is not None else []
        self.browse_pages = browse_pages if browse_pages is not None else {}
        self.details = details if details is not None else {}
        self.critic_reviews = critic_reviews if critic_reviews is not None else {}
        self.user_reviews = user_reviews if user_reviews is not None else {}
        self.fail_detail_slugs = fail_detail_slugs or set()
        self.fail_reviews_slugs = fail_reviews_slugs or set()
        self.detail_delay_seconds = detail_delay_seconds

        self.new_releases_calls: int = 0
        self.browse_calls: list[int] = []
        self.detail_calls: list[str] = []
        self.started_event = asyncio.Event()
        self.release_event: asyncio.Event | None = None

    async def fetch_new_releases(self, limit: int = 20) -> FinderPage:
        self.new_releases_calls += 1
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
        self.browse_calls.append(page)
        if page in self.browse_pages:
            return self.browse_pages[page]
        return FinderPage(items=[], total_results=0, page=page, page_size=page_size, has_next=False)

    async def fetch_game_detail(self, slug: str) -> MetacriticGameDetail:
        self.detail_calls.append(slug)
        self.started_event.set()
        if self.release_event is not None:
            await self.release_event.wait()
        if self.detail_delay_seconds > 0:
            await asyncio.sleep(self.detail_delay_seconds)
        if slug in self.fail_detail_slugs:
            raise MetacriticClientError(f"Simulated Metacritic detail failure for {slug}")
        if slug in self.details:
            return self.details[slug]
        return _make_detail(slug)

    async def fetch_critic_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        if slug in self.fail_reviews_slugs:
            raise MetacriticClientError(f"Simulated Metacritic reviews failure for {slug}")
        return list(self.critic_reviews.get(slug, _default_critic_reviews(slug)))[:limit]

    async def fetch_user_reviews(self, slug: str, limit: int = 40) -> list[MetacriticReview]:
        if slug in self.fail_reviews_slugs:
            raise MetacriticClientError(f"Simulated Metacritic user reviews failure for {slug}")
        return list(self.user_reviews.get(slug, _default_user_reviews(slug)))[:limit]


class FakeYouTubeService:
    def __init__(self, results: dict[str, YouTubeLetsPlayResult] | None = None) -> None:
        self.results = results or {}
        self.calls: list[str] = []

    async def fetch_game_lets_play(self, game_title: str) -> YouTubeLetsPlayResult:
        self.calls.append(game_title)
        if game_title in self.results:
            return self.results[game_title]
        return YouTubeLetsPlayResult(
            game_title=game_title,
            status="ok",
            source="yt_dlp",
            video_id=f"vid-{game_title.lower().replace(' ', '-')}",
            video_url=f"https://www.youtube.com/watch?v={game_title.lower().replace(' ', '-')}",
            video_title=f"{game_title} Let's Play",
            view_count=12_500,
            transcript_text=f"Great gameplay commentary for {game_title}.",
        )


class FakeLLMService:
    def __init__(self) -> None:
        self.critic_calls: list[str] = []
        self.user_calls: list[str] = []
        self.youtube_calls: list[str] = []
        self.embedding_calls: list[str] = []

    async def summarize_critic_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        self.critic_calls.append(game_title)
        first_quote = getattr(reviews[0], "quote", str(reviews[0])) if reviews else ""
        return SummaryResult(
            status="ok",
            likes=["Отличный геймплей"],
            dislikes=["Мелкие баги"],
            summary=f"Критики хвалят {game_title}: {first_quote}",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("critic_reviews", reviews),
        )

    async def summarize_user_reviews(
        self, game_title: str, reviews: Sequence[Any]
    ) -> SummaryResult:
        self.user_calls.append(game_title)
        return SummaryResult(
            status="ok",
            likes=["Атмосфера"],
            dislikes=["Сложность"],
            summary=f"Игрокам нравится {game_title}.",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("user_reviews", reviews),
        )

    async def summarize_youtube_transcript(
        self, game_title: str, transcript_text: str | None
    ) -> SummaryResult:
        self.youtube_calls.append(game_title)
        items = [transcript_text] if transcript_text and transcript_text.strip() else []
        return SummaryResult(
            status="ok",
            likes=["Живой геймплей"],
            dislikes=["Долгий туториал"],
            summary=f"Летсплей показывает сильные стороны {game_title}.",
            provider="deepseek",
            model="deepseek-chat",
            input_hash=compute_input_hash("youtube_transcript", items),
        )

    async def create_embedding(self, text: str) -> list[float] | None:
        self.embedding_calls.append(text)
        vec = [0.0] * 1536
        vec[0] = 0.5
        vec[1] = float(len(text) % 100) / 100.0
        return vec


def _make_finder_item(slug: str, title: str | None = None) -> FinderGameItem:
    return FinderGameItem(
        slug=slug,
        title=title or slug.replace("-", " ").title(),
        metascore=82,
        genres=["Action"],
        platforms=["PC"],
    )


def _make_detail(
    slug: str,
    *,
    title: str | None = None,
    description: str = "Fun action game.",
    platforms: list[MetacriticPlatformScore] | None = None,
) -> MetacriticGameDetail:
    resolved_platforms = platforms or [
        MetacriticPlatformScore(
            platform_name="PC",
            platform_slug="pc",
            metascore=82,
            userscore=Decimal("8.1"),
            is_lead_platform=True,
        ),
        MetacriticPlatformScore(
            platform_name="PlayStation 5",
            platform_slug="playstation-5",
            metascore=85,
            userscore=None,
            is_lead_platform=False,
        ),
    ]
    metascores = [p.metascore for p in resolved_platforms if p.metascore is not None]
    userscores = [p.userscore for p in resolved_platforms if p.userscore is not None]
    return MetacriticGameDetail(
        slug=slug,
        title=title or slug.replace("-", " ").title(),
        developer="Test Studio",
        description=description,
        genres=["Action", "RPG"],
        platforms=resolved_platforms,
        max_metascore=max(metascores) if metascores else None,
        max_userscore=max(userscores) if userscores else None,
        critic_reviews_count=10,
        user_reviews_count=20,
    )


def _default_critic_reviews(slug: str) -> list[MetacriticReview]:
    return [MetacriticReview(quote=f"Critic review 1 for {slug}", score=Decimal("85.0"))]


def _default_user_reviews(slug: str) -> list[MetacriticReview]:
    return [MetacriticReview(quote=f"User review 1 for {slug}", score=Decimal("8.5"))]


@pytest.fixture
async def db_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    test_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async def _truncate() -> None:
        async with test_engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE crawl_runs, crawl_state, game_platforms, games "
                    "RESTART IDENTITY CASCADE"
                )
            )

    await _truncate()
    try:
        yield factory
    finally:
        await _truncate()
        await test_engine.dispose()


async def test_daily_cycle_transition_and_browse_pagination_preserves_remaining_items(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    clock = FakeClock(datetime(2026, 12, 4, 10, 0, tzinfo=UTC))

    # 5 games in new_releases, 50 games on browse_new page 1, 50 games on browse_new page 2.
    nr_items = [_make_finder_item(f"nr-{i}") for i in range(1, 6)]
    p1_items = [_make_finder_item(f"bn1-{i}") for i in range(1, 51)]
    p2_items = [_make_finder_item(f"bn2-{i}") for i in range(1, 51)]

    mc = FakeMetacriticClient(
        new_releases_items=nr_items,
        browse_pages={
            1: FinderPage(
                items=p1_items, total_results=100, page=1, page_size=50, offset=0, has_next=True
            ),
            2: FinderPage(
                items=p2_items, total_results=100, page=2, page_size=50, offset=50, has_next=False
            ),
        },
    )
    yt = FakeYouTubeService()
    llm = FakeLLMService()

    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=mc,
        youtube_service=yt,
        llm_service=llm,
        batch_size=20,
        worker_count=2,
        manual_cooldown_seconds=0,
        now_fn=clock,
    )

    # Run 1 (Day 1): exhausts 5 from new_releases -> switches to browse_new page 1, takes 15.
    # 35 items still remain on page 1 -> current_page must stay 1!
    res1 = await orch.run_crawl(trigger="manual")
    assert res1.status == "completed"
    assert res1.mode == "new_releases+browse_new"
    assert res1.games_discovered == 20
    assert res1.games_processed == 20
    assert res1.current_page == 1

    async with db_session_factory() as s:
        state = (await s.execute(select(CrawlState))).scalar_one()
        assert state.crawl_date == clock().date()
        assert state.mode == "browse_new"
        assert state.current_page == 1

    # Run 2 (Day 1): starts in browse_new page 1, skips the 15 processed in Run 1, takes next 20.
    # 15 items still remain on page 1 -> current_page must STILL stay 1!
    res2 = await orch.run_crawl(trigger="manual")
    assert res2.mode == "browse_new"
    assert res2.games_discovered == 20
    assert res2.games_processed == 20
    assert res2.current_page == 1
    assert mc.new_releases_calls == 1  # did not re-query new_releases on same day

    # Run 3 (Day 1): takes remaining 15 from page 1 -> page 1 exhausted, advances to page 2
    # and immediately fills the remaining 5 slots from page 2!
    res3 = await orch.run_crawl(trigger="manual")
    assert res3.games_discovered == 20
    assert res3.games_processed == 20
    assert res3.current_page == 2
    assert mc.browse_calls == [1, 1, 1, 2]

    async with db_session_factory() as s:
        total_games = len((await s.execute(select(Game.slug))).scalars().all())
        assert total_games == 60  # 5 + 50 + 5, zero skipped games from page 1!

    # Day 2: UTC date rolls over -> CrawlState resets back to new_releases!
    clock.advance(days=1)
    res4 = await orch.run_crawl(trigger="manual", limit=5)
    assert res4.mode == "new_releases"
    assert res4.games_discovered == 5
    assert res4.games_processed == 5
    assert mc.new_releases_calls == 2


async def test_skips_already_processed_today_and_respects_page_cap(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    today_items = [_make_finder_item(f"done-{i}") for i in range(1, 6)]
    fresh_item = _make_finder_item("fresh-game")

    async with db_session_factory() as s:
        for item in today_items:
            s.add(Game(slug=item.slug, title=item.title, last_processed_date=now))
        await s.commit()

    mc = FakeMetacriticClient(
        new_releases_items=today_items,
        browse_pages={
            1: FinderPage(
                items=today_items, total_results=200, page=1, page_size=50, has_next=True
            ),
            2: FinderPage(
                items=today_items, total_results=200, page=2, page_size=50, has_next=True
            ),
            3: FinderPage(
                items=[fresh_item], total_results=200, page=3, page_size=50, has_next=True
            ),
        },
    )
    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=mc,
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        batch_size=5,
        max_browse_pages=2,  # cap stops before page 3
        manual_cooldown_seconds=0,
        now_fn=lambda: now,
    )

    res = await orch.run_crawl(trigger="manual")
    assert res.games_discovered == 0
    assert res.games_processed == 0
    assert mc.browse_calls == [1, 2]
    assert mc.detail_calls == []


async def test_llm_sha256_cache_hit_youtube_skip_and_embedding_reuse(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    clock = FakeClock(datetime(2026, 12, 4, 9, 0, tzinfo=UTC))
    slug = "cached-rpg"
    mc = FakeMetacriticClient(new_releases_items=[_make_finder_item(slug, "Cached RPG")])
    yt = FakeYouTubeService()
    llm = FakeLLMService()

    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=mc,
        youtube_service=yt,
        llm_service=llm,
        batch_size=5,
        manual_cooldown_seconds=0,
        now_fn=clock,
    )

    # Day 1: fresh crawl calls LLM (critic, user, youtube), YouTube search, and embedding.
    res1 = await orch.run_crawl(trigger="manual")
    assert res1.games_processed == 1
    assert res1.llm_calls == 3
    assert res1.llm_cache_hits == 0
    assert res1.youtube_fetched == 1
    assert res1.youtube_skipped == 0
    assert res1.embeddings_updated == 1

    # Day 2: same reviews + same metadata + youtube status == "ok" ->
    # 0 LLM calls, 2 LLM cache hits (critic + user), YouTube skipped, embedding NOT recomputed!
    clock.advance(days=1)
    res2 = await orch.run_crawl(trigger="manual")
    assert res2.games_processed == 1
    assert res2.llm_calls == 0
    assert res2.llm_cache_hits == 2
    assert res2.youtube_fetched == 0
    assert res2.youtube_skipped == 1
    assert res2.embeddings_updated == 0
    assert len(yt.calls) == 1
    assert len(llm.embedding_calls) == 1

    # Day 3: critic reviews changed -> critic LLM runs + embedding recomputed;
    # user still cached, YouTube skipped.
    clock.advance(days=1)
    mc.critic_reviews[slug] = [
        MetacriticReview(quote="Brand new expansion review!", score=Decimal("92.0"))
    ]
    res3 = await orch.run_crawl(trigger="manual")
    assert res3.llm_calls == 1
    assert res3.llm_cache_hits == 1
    assert res3.youtube_skipped == 1
    assert res3.embeddings_updated == 1
    assert len(llm.critic_calls) == 2
    assert len(llm.user_calls) == 1
    assert len(llm.youtube_calls) == 1
    assert len(llm.embedding_calls) == 2

    async with db_session_factory() as s:
        game = (
            await s.execute(
                select(Game).options(selectinload(Game.platforms)).where(Game.slug == slug)
            )
        ).scalar_one()
        assert game.max_metascore == 85
        assert game.max_userscore == Decimal("8.1")
        assert len(game.platforms) == 2
        expected_profile = build_game_embedding_profile(game)
        assert expected_profile in llm.embedding_calls[-1]


async def test_metacritic_failure_does_not_set_last_processed_date_or_abort_batch(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    mc = FakeMetacriticClient(
        new_releases_items=[
            _make_finder_item("good-game-1"),
            _make_finder_item("bad-detail-game"),
            _make_finder_item("bad-reviews-game"),
            _make_finder_item("good-game-2"),
        ],
        fail_detail_slugs={"bad-detail-game"},
        fail_reviews_slugs={"bad-reviews-game"},
    )
    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=mc,
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        batch_size=10,
        worker_count=2,
        manual_cooldown_seconds=0,
        now_fn=lambda: now,
    )

    res = await orch.run_crawl(trigger="manual")
    assert res.status == "completed"
    assert res.games_discovered == 4
    assert res.games_processed == 2
    assert res.games_failed == 2

    snap = orch.monitor.snapshot()
    assert snap.is_running is False
    assert all(w.state == "idle" for w in snap.workers)

    async with db_session_factory() as s:
        stmt = select(Game).options(selectinload(Game.platforms))
        games = {g.slug: g for g in (await s.execute(stmt)).scalars().all()}
        assert games["good-game-1"].last_processed_date is not None
        assert games["good-game-2"].last_processed_date is not None
        # Detail failure: not saved at all
        assert "bad-detail-game" not in games
        # Reviews failure after detail saved: card + platforms saved,
        # but last_processed_date stays None.
        assert games["bad-reviews-game"].last_processed_date is None
        assert games["bad-reviews-game"].max_metascore == 85
        assert len(games["bad-reviews-game"].platforms) == 2


async def test_single_flight_lock_and_manual_cooldown_and_stale_run_reset(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    clock = FakeClock(datetime(2026, 12, 4, 10, 0, tzinfo=UTC))

    # Seed a stale 'running' row (> 25 minutes old) to verify auto-reset on startup/run_crawl.
    async with db_session_factory() as s:
        stale_run = CrawlRun(
            status="running",
            trigger="scheduler",
            mode="new_releases",
            started_at=clock() - timedelta(minutes=30),
        )
        s.add(stale_run)
        await s.commit()
        stale_id = stale_run.id

    mc = FakeMetacriticClient(new_releases_items=[_make_finder_item("lock-test-game")])
    mc.release_event = asyncio.Event()

    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=mc,
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        batch_size=5,
        stale_run_minutes=25,
        manual_cooldown_seconds=90,
        now_fn=clock,
    )

    task = asyncio.create_task(orch.run_crawl(trigger="manual"))
    await mc.started_event.wait()

    # Stale run should already be reset to failed while new run is running.
    async with db_session_factory() as s:
        stale_row = (await s.execute(select(CrawlRun).where(CrawlRun.id == stale_id))).scalar_one()
        assert stale_row.status == "failed"
        assert stale_row.finished_at is not None

    # Concurrent manual trigger -> 409 CrawlAlreadyRunningError
    with pytest.raises(CrawlAlreadyRunningError):
        await orch.run_crawl(trigger="manual")

    # Concurrent scheduler trigger -> silently skipped
    skipped = await orch.run_crawl(trigger="scheduler")
    assert skipped.status == "skipped"
    assert skipped.reason == "already_running"

    # Let the active run finish.
    mc.release_event.set()
    finished = await task
    assert finished.status == "completed"

    # Immediate manual retry within 90s cooldown -> 429 CrawlCooldownError
    clock.advance(seconds=30)
    with pytest.raises(CrawlCooldownError) as exc_info:
        await orch.run_crawl(trigger="manual")
    assert exc_info.value.retry_after_seconds > 0

    # After cooldown passes -> manual run succeeds.
    clock.advance(seconds=61)
    res_after = await orch.run_crawl(trigger="manual")
    assert res_after.status == "completed"


async def test_run_finalized_as_failed_on_discovery_error(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    class FailingMetacriticClient(FakeMetacriticClient):
        async def fetch_new_releases(self, limit: int = 20) -> FinderPage:
            raise MetacriticClientError("Metacritic down")

    orch = CrawlOrchestrator(
        session_factory=db_session_factory,
        metacritic_client=FailingMetacriticClient(),
        youtube_service=FakeYouTubeService(),
        llm_service=FakeLLMService(),
        manual_cooldown_seconds=0,
    )

    with pytest.raises(MetacriticClientError, match="Metacritic down"):
        await orch.run_crawl(trigger="manual")

    assert orch.is_running is False
    assert orch.monitor.snapshot().is_running is False
    assert orch.monitor.snapshot().last_status == "failed"

    async with db_session_factory() as s:
        run_row = (await s.execute(select(CrawlRun))).scalar_one()
        assert run_row.status == "failed"
        assert run_row.finished_at is not None
        assert "Metacritic down" in (run_row.error_message or "")
