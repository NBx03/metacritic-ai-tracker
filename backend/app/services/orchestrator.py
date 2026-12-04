from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import CrawlRun, CrawlState, Game, GamePlatform
from app.db.session import AsyncSessionLocal
from app.services.llm import LLMService, SummaryResult, compute_input_hash
from app.services.metacritic import (
    FinderGameItem,
    MetacriticClient,
    MetacriticGameDetail,
    MetacriticReview,
)
from app.services.monitor import CrawlMonitor
from app.services.similarity import build_game_embedding_profile
from app.services.youtube import YouTubeLetsPlayService

DEFAULT_NEW_RELEASES_LIMIT = 20
DEFAULT_BROWSE_PAGE_SIZE = 50


class CrawlError(RuntimeError):
    """Base error for crawl orchestration."""


class CrawlAlreadyRunningError(CrawlError):
    """Raised when a manual crawl is triggered while another crawl is active (HTTP 409)."""


class CrawlCooldownError(CrawlError):
    """Raised when a manual crawl is triggered during the cooldown window (HTTP 429)."""

    def __init__(self, message: str, *, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class CrawlRunResult(BaseModel):
    run_id: int | None = None
    status: Literal["completed", "failed", "skipped"]
    trigger: Literal["manual", "scheduler"]
    reason: str | None = None
    mode: str | None = None
    crawl_date: date | None = None
    current_page: int = 0
    games_discovered: int = 0
    games_processed: int = 0
    games_failed: int = 0
    llm_cache_hits: int = 0
    llm_calls: int = 0
    youtube_skipped: int = 0
    youtube_fetched: int = 0
    embeddings_updated: int = 0


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _summary_to_dict(result: SummaryResult) -> dict[str, Any]:
    return {
        "likes": result.likes,
        "dislikes": result.dislikes,
        "summary": result.summary,
        "provider": result.provider,
        "model": result.model,
    }


class CrawlOrchestrator:
    """Coordinates daily Metacritic discovery, worker pool processing, caching, and monitoring."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        metacritic_client: MetacriticClient | None = None,
        youtube_service: YouTubeLetsPlayService | None = None,
        llm_service: LLMService | None = None,
        monitor: CrawlMonitor | None = None,
        batch_size: int | None = None,
        worker_count: int | None = None,
        new_releases_limit: int = DEFAULT_NEW_RELEASES_LIMIT,
        browse_page_size: int = DEFAULT_BROWSE_PAGE_SIZE,
        max_browse_pages: int | None = None,
        stale_run_minutes: int | None = None,
        manual_cooldown_seconds: int | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._metacritic = metacritic_client or MetacriticClient()
        self._youtube = youtube_service or YouTubeLetsPlayService()
        self._llm = llm_service or LLMService()
        self._now = now_fn or _utc_now

        self._batch_size = max(1, batch_size if batch_size is not None else settings.BATCH_SIZE)
        self._worker_count = max(
            1, worker_count if worker_count is not None else settings.CRAWLER_WORKERS
        )
        self._new_releases_limit = max(1, new_releases_limit)
        self._browse_page_size = max(1, browse_page_size)
        self._max_browse_pages = max(
            1,
            max_browse_pages
            if max_browse_pages is not None
            else settings.CRAWL_MAX_BROWSE_PAGES,
        )
        self._stale_run_minutes = max(
            1,
            stale_run_minutes
            if stale_run_minutes is not None
            else settings.CRAWL_STALE_RUN_MINUTES,
        )
        self._manual_cooldown_seconds = max(
            0,
            manual_cooldown_seconds
            if manual_cooldown_seconds is not None
            else settings.MANUAL_COOLDOWN_SECONDS,
        )

        self._monitor = monitor or CrawlMonitor(
            worker_count=self._worker_count,
            now_fn=self._now,
        )
        self._monitor.ensure_workers(self._worker_count)
        self._lock = asyncio.Lock()

    @property
    def monitor(self) -> CrawlMonitor:
        return self._monitor

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    async def close(self) -> None:
        """Close underlying async service clients if they expose a close() method."""
        for client in (self._metacritic, self._youtube, self._llm):
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                await close_fn()

    async def _reset_stale_runs_in_session(self, session: AsyncSession) -> int:
        now = self._now()
        cutoff = now - timedelta(minutes=self._stale_run_minutes)
        stmt = (
            update(CrawlRun)
            .where(CrawlRun.status == "running", CrawlRun.started_at < cutoff)
            .values(
                status="failed",
                finished_at=now,
                error_message="Marked as failed automatically (stale running crawl timeout)",
            )
            .returning(CrawlRun.id)
        )
        reset_ids = list((await session.execute(stmt)).scalars().all())
        if reset_ids:
            self._monitor.log(
                "warning",
                f"Reset {len(reset_ids)} stale crawl run(s) to failed: {reset_ids}",
            )
        return len(reset_ids)

    async def reset_stale_runs(self) -> int:
        """Mark stale 'running' crawl_runs rows older than stale_run_minutes as 'failed'."""
        async with self._session_factory() as session:
            count = await self._reset_stale_runs_in_session(session)
            await session.commit()
            return count

    async def _get_or_reset_crawl_state(
        self,
        session: AsyncSession,
        today_utc: date,
    ) -> CrawlState:
        stmt = select(CrawlState).order_by(CrawlState.id.asc()).limit(1)
        state = (await session.execute(stmt)).scalar_one_or_none()
        if state is None:
            state = CrawlState(
                crawl_date=today_utc,
                mode="new_releases",
                current_page=0,
            )
            session.add(state)
            await session.flush()
            return state

        if state.crawl_date != today_utc:
            state.crawl_date = today_utc
            state.mode = "new_releases"
            state.current_page = 0
            await session.flush()
        return state

    async def _compute_cooldown_remaining_in_session(
        self,
        session: AsyncSession,
        now: datetime,
    ) -> int:
        if self._manual_cooldown_seconds <= 0:
            return 0
        last_stmt = (
            select(CrawlRun)
            .where(CrawlRun.status == "completed")
            .order_by(CrawlRun.finished_at.desc().nullslast(), CrawlRun.id.desc())
            .limit(1)
        )
        last_run = (await session.execute(last_stmt)).scalar_one_or_none()
        if last_run is None:
            return 0
        ref_ts = _ensure_utc(last_run.finished_at or last_run.started_at)
        cooldown_delta = timedelta(seconds=self._manual_cooldown_seconds)
        elapsed = _ensure_utc(now) - ref_ts
        if elapsed < cooldown_delta:
            return max(1, int((cooldown_delta - elapsed).total_seconds()))
        return 0

    async def get_cooldown_remaining_seconds(self) -> int:
        """Return remaining manual cooldown seconds (0 if manual trigger is allowed)."""
        if self._manual_cooldown_seconds <= 0:
            return 0
        async with self._session_factory() as session:
            return await self._compute_cooldown_remaining_in_session(session, self._now())

    async def _check_preconditions_and_create_run(
        self,
        *,
        trigger: Literal["manual", "scheduler"],
        bypass_cooldown: bool,
    ) -> tuple[int, str, date, int] | None:
        now = self._now()
        today_utc = _ensure_utc(now).date()

        async with self._session_factory() as session:
            await self._reset_stale_runs_in_session(session)

            active_stmt = select(CrawlRun.id).where(CrawlRun.status == "running").limit(1)
            active_run_id = (await session.execute(active_stmt)).scalar_one_or_none()
            if active_run_id is not None:
                await session.commit()
                if trigger == "scheduler":
                    return None
                raise CrawlAlreadyRunningError(
                    f"Crawl run #{active_run_id} is already running."
                )

            if trigger == "manual" and not bypass_cooldown:
                retry_after = await self._compute_cooldown_remaining_in_session(session, now)
                if retry_after > 0:
                    await session.commit()
                    raise CrawlCooldownError(
                        f"Manual crawl cooldown active. Retry in {retry_after} seconds.",
                        retry_after_seconds=retry_after,
                    )

            state = await self._get_or_reset_crawl_state(session, today_utc)
            crawl_run = CrawlRun(
                status="running",
                trigger=trigger,
                mode=state.mode,
                started_at=now,
            )
            session.add(crawl_run)
            await session.flush()
            run_id = crawl_run.id
            initial_mode = state.mode
            initial_page = state.current_page
            await session.commit()
            return run_id, initial_mode, today_utc, initial_page

    async def _filter_unprocessed_today(
        self,
        session: AsyncSession,
        items: Sequence[FinderGameItem],
        today_utc: date,
        already_selected: set[str],
    ) -> list[FinderGameItem]:
        candidate_slugs = [
            item.slug for item in items if item.slug and item.slug not in already_selected
        ]
        if not candidate_slugs:
            return []

        day_start = datetime(today_utc.year, today_utc.month, today_utc.day, tzinfo=UTC)
        day_end = day_start + timedelta(days=1)
        stmt = select(Game.slug).where(
            Game.slug.in_(candidate_slugs),
            Game.last_processed_date >= day_start,
            Game.last_processed_date < day_end,
        )
        processed_today = set((await session.execute(stmt)).scalars().all())

        unprocessed: list[FinderGameItem] = []
        seen_in_page: set[str] = set()
        for item in items:
            if not item.slug or item.slug in already_selected or item.slug in seen_in_page:
                continue
            seen_in_page.add(item.slug)
            if item.slug not in processed_today:
                unprocessed.append(item)
        return unprocessed

    async def _discover_batch(
        self,
        *,
        today_utc: date,
        batch_limit: int,
    ) -> tuple[list[FinderGameItem], str, str, int]:
        """Discover up to batch_limit games not processed today and persist updated crawl_state."""
        batch: list[FinderGameItem] = []
        selected_slugs: set[str] = set()
        modes_used: list[str] = []

        async with self._session_factory() as session:
            state = await self._get_or_reset_crawl_state(session, today_utc)
            next_mode = state.mode
            next_page = state.current_page

            if next_mode == "new_releases":
                modes_used.append("new_releases")
                self._monitor.update_run_progress(mode="new_releases", current_page=0)
                self._monitor.log("info", "Discovering games from Metacritic new_releases")
                finder_page = await self._metacritic.fetch_new_releases(
                    limit=self._new_releases_limit
                )
                unprocessed = await self._filter_unprocessed_today(
                    session, finder_page.items, today_utc, selected_slugs
                )
                needed = batch_limit - len(batch)
                taken = unprocessed[:needed]
                batch.extend(taken)
                selected_slugs.update(item.slug for item in taken)

                if len(unprocessed) <= needed:
                    next_mode = "browse_new"
                    next_page = 1

            if next_mode == "browse_new" and len(batch) < batch_limit:
                modes_used.append("browse_new")
                page = max(1, next_page)
                pages_fetched = 0

                while len(batch) < batch_limit and pages_fetched < self._max_browse_pages:
                    pages_fetched += 1
                    self._monitor.update_run_progress(mode="browse_new", current_page=page)
                    self._monitor.log(
                        "info",
                        f"Discovering games from Metacritic browse_new page {page}",
                    )
                    finder_page = await self._metacritic.fetch_browse_new(
                        page=page,
                        page_size=self._browse_page_size,
                    )
                    if not finder_page.items:
                        next_page = page
                        break

                    unprocessed = await self._filter_unprocessed_today(
                        session, finder_page.items, today_utc, selected_slugs
                    )
                    needed = batch_limit - len(batch)
                    taken = unprocessed[:needed]
                    batch.extend(taken)
                    selected_slugs.update(item.slug for item in taken)

                    if len(unprocessed) <= needed:
                        if finder_page.has_next:
                            page += 1
                            next_page = page
                        else:
                            next_page = page
                            break
                    else:
                        # Keep current_page unchanged when unprocessed games remain on this page.
                        next_page = page
                        break

                if len(batch) < batch_limit and pages_fetched >= self._max_browse_pages:
                    self._monitor.log(
                        "warning",
                        f"Reached max browse_new page cap ({self._max_browse_pages}) "
                        f"with {len(batch)}/{batch_limit} games discovered",
                    )

            state.crawl_date = today_utc
            state.mode = next_mode
            state.current_page = next_page
            await session.commit()

        run_mode = "+".join(dict.fromkeys(modes_used)) if modes_used else next_mode
        return batch, run_mode, next_mode, next_page

    async def _upsert_game_and_platforms(
        self,
        session: AsyncSession,
        item: FinderGameItem,
        detail: MetacriticGameDetail,
    ) -> tuple[Game, str, bool]:
        slug = (detail.slug or item.slug).strip()[:255]
        stmt = select(Game).options(selectinload(Game.platforms)).where(Game.slug == slug)
        game = (await session.execute(stmt)).scalar_one_or_none()

        previous_profile = build_game_embedding_profile(game) if game is not None else ""
        had_embedding = game is not None and game.embedding is not None

        resolved_title = (detail.title or item.title).strip()[:512]
        if game is None:
            game = Game(slug=slug, title=resolved_title)
            session.add(game)

        game.title = resolved_title
        game.cover_url = detail.cover_url or item.cover_url
        game.developer = detail.developer[:255] if detail.developer else None
        game.genres = detail.genres or item.genres
        game.description = detail.description
        game.release_date = detail.release_date or item.release_date
        game.video_url = detail.video_url
        game.critic_reviews_count = detail.critic_reviews_count
        game.user_reviews_count = detail.user_reviews_count
        await session.flush()

        deduped_platforms: dict[str, dict[str, Any]] = {}
        for platform in detail.platforms:
            p_slug = platform.platform_slug.strip()[:128]
            p_name = platform.platform_name.strip()[:128]
            if not p_slug or not p_name:
                continue
            existing = deduped_platforms.get(p_slug)
            if existing is None:
                deduped_platforms[p_slug] = {
                    "game_id": game.id,
                    "platform_name": p_name,
                    "platform_slug": p_slug,
                    "metascore": platform.metascore,
                    "userscore": platform.userscore,
                }
            else:
                if existing["metascore"] is None and platform.metascore is not None:
                    existing["metascore"] = platform.metascore
                if existing["userscore"] is None and platform.userscore is not None:
                    existing["userscore"] = platform.userscore

        if deduped_platforms:
            upsert_stmt = pg_insert(GamePlatform).values(list(deduped_platforms.values()))
            upsert_stmt = upsert_stmt.on_conflict_do_update(
                constraint="uq_game_platforms_game_id_platform_slug",
                set_={
                    "platform_name": upsert_stmt.excluded.platform_name,
                    "metascore": upsert_stmt.excluded.metascore,
                    "userscore": upsert_stmt.excluded.userscore,
                },
            )
            await session.execute(upsert_stmt)

        platforms_stmt = select(GamePlatform).where(GamePlatform.game_id == game.id)
        db_platforms = list((await session.execute(platforms_stmt)).scalars().all())
        metascores = [p.metascore for p in db_platforms if p.metascore is not None]
        userscores = [p.userscore for p in db_platforms if p.userscore is not None]

        game.max_metascore = max(metascores) if metascores else detail.max_metascore
        game.max_userscore = max(userscores) if userscores else detail.max_userscore

        await session.commit()
        return game, previous_profile, had_embedding

    async def _summarize_reviews_with_cache(
        self,
        *,
        slot: str,
        game: Game,
        kind: Literal["critic", "user"],
        reviews: Sequence[MetacriticReview],
    ) -> None:
        hash_kind = "critic_reviews" if kind == "critic" else "user_reviews"
        stage = "critic_summary" if kind == "critic" else "user_summary"
        summary_attr = "critic_summary" if kind == "critic" else "user_summary"
        hash_attr = "critic_summary_hash" if kind == "critic" else "user_summary_hash"
        status_attr = "critic_summary_status" if kind == "critic" else "user_summary_status"
        summarize_fn = (
            self._llm.summarize_critic_reviews
            if kind == "critic"
            else self._llm.summarize_user_reviews
        )

        input_hash = compute_input_hash(hash_kind, reviews)
        existing_summary = getattr(game, summary_attr)
        existing_hash = getattr(game, hash_attr)

        if existing_hash == input_hash and existing_summary is not None:
            self._monitor.increment(llm_cache_hits=1)
            self._monitor.log(
                "info",
                f"LLM cache hit ({kind}) for {game.slug}",
                slot=slot,
                game_slug=game.slug,
                stage=stage,
            )
            return

        if not reviews:
            setattr(game, summary_attr, None)
            setattr(game, hash_attr, input_hash)
            setattr(game, status_attr, "insufficient_data")
            return

        self._monitor.set_worker(
            slot,
            "working",
            game_slug=game.slug,
            game_title=game.title,
            stage=stage,
        )
        try:
            result = await summarize_fn(game.title, reviews)
        except Exception as exc:
            setattr(game, status_attr, "error")
            self._monitor.log(
                "warning",
                f"LLM {kind} summary failed for {game.slug}: {exc}",
                slot=slot,
                game_slug=game.slug,
                stage=stage,
            )
            return

        if result.status == "ok":
            setattr(game, summary_attr, _summary_to_dict(result))
            setattr(game, hash_attr, result.input_hash)
            setattr(game, status_attr, "ok")
            self._monitor.increment(llm_calls=1)
        else:
            setattr(game, summary_attr, None)
            setattr(game, hash_attr, result.input_hash)
            setattr(game, status_attr, result.status)

    async def _process_youtube_with_cache(
        self,
        *,
        slot: str,
        game: Game,
    ) -> None:
        if game.youtube_summary_status == "ok" and game.youtube_summary is not None:
            self._monitor.increment(youtube_skipped=1)
            self._monitor.log(
                "info",
                f"Skipping YouTube search for {game.slug} (already ok)",
                slot=slot,
                game_slug=game.slug,
                stage="youtube_skip",
            )
            return

        self._monitor.set_worker(
            slot,
            "working",
            game_slug=game.slug,
            game_title=game.title,
            stage="youtube_search",
        )
        try:
            yt_result = await self._youtube.fetch_game_lets_play(game.title)
        except Exception as exc:
            game.youtube_summary_status = "error"
            self._monitor.log(
                "warning",
                f"YouTube search failed for {game.slug}: {exc}",
                slot=slot,
                game_slug=game.slug,
                stage="youtube_search",
            )
            return

        self._monitor.increment(youtube_fetched=1)
        if yt_result.video_url:
            game.youtube_video_url = yt_result.video_url
        if yt_result.video_title:
            game.youtube_video_title = yt_result.video_title[:512]
        if yt_result.view_count is not None:
            game.youtube_video_views = yt_result.view_count

        if yt_result.status != "ok" or not yt_result.transcript_text:
            game.youtube_summary_status = yt_result.status
            return

        yt_hash = compute_input_hash("youtube_transcript", yt_result.transcript_text)
        if game.youtube_summary_hash == yt_hash and game.youtube_summary is not None:
            game.youtube_summary_status = "ok"
            self._monitor.increment(llm_cache_hits=1)
            return

        self._monitor.set_worker(
            slot,
            "working",
            game_slug=game.slug,
            game_title=game.title,
            stage="youtube_summary",
        )
        try:
            yt_summary = await self._llm.summarize_youtube_transcript(
                game.title, yt_result.transcript_text
            )
        except Exception as exc:
            game.youtube_summary_status = "error"
            self._monitor.log(
                "warning",
                f"LLM youtube summary failed for {game.slug}: {exc}",
                slot=slot,
                game_slug=game.slug,
                stage="youtube_summary",
            )
            return

        if yt_summary.status == "ok":
            game.youtube_summary = _summary_to_dict(yt_summary)
            game.youtube_summary_hash = yt_summary.input_hash
            game.youtube_summary_status = "ok"
            self._monitor.increment(llm_calls=1)
        else:
            game.youtube_summary_hash = yt_summary.input_hash
            game.youtube_summary_status = yt_summary.status

    async def _process_game_item(self, *, slot: str, item: FinderGameItem) -> None:
        async with self._session_factory() as session:
            self._monitor.set_worker(
                slot,
                "working",
                game_slug=item.slug,
                game_title=item.title,
                stage="metacritic_detail",
            )
            try:
                detail = await self._metacritic.fetch_game_detail(item.slug)
            except Exception as exc:
                self._monitor.increment(failed=1)
                self._monitor.log(
                    "error",
                    f"Metacritic detail failed for {item.slug}: {exc}",
                    slot=slot,
                    game_slug=item.slug,
                    stage="metacritic_detail",
                )
                return

            self._monitor.set_worker(
                slot,
                "working",
                game_slug=item.slug,
                game_title=detail.title or item.title,
                stage="saving_metadata",
            )
            game, previous_profile, had_embedding = await self._upsert_game_and_platforms(
                session, item, detail
            )

            self._monitor.set_worker(
                slot,
                "working",
                game_slug=game.slug,
                game_title=game.title,
                stage="metacritic_reviews",
            )
            try:
                critic_reviews = await self._metacritic.fetch_critic_reviews(game.slug)
                user_reviews = await self._metacritic.fetch_user_reviews(game.slug)
            except Exception as exc:
                self._monitor.increment(failed=1)
                self._monitor.log(
                    "error",
                    f"Metacritic reviews failed for {game.slug}: {exc}",
                    slot=slot,
                    game_slug=game.slug,
                    stage="metacritic_reviews",
                )
                return

            if game.critic_reviews_count == 0 and critic_reviews:
                game.critic_reviews_count = len(critic_reviews)
            if game.user_reviews_count == 0 and user_reviews:
                game.user_reviews_count = len(user_reviews)

            await self._summarize_reviews_with_cache(
                slot=slot, game=game, kind="critic", reviews=critic_reviews
            )
            await self._summarize_reviews_with_cache(
                slot=slot, game=game, kind="user", reviews=user_reviews
            )
            await self._process_youtube_with_cache(slot=slot, game=game)

            new_profile = build_game_embedding_profile(game)
            if new_profile and (not had_embedding or new_profile != previous_profile):
                self._monitor.set_worker(
                    slot,
                    "working",
                    game_slug=game.slug,
                    game_title=game.title,
                    stage="embedding",
                )
                vector = await self._llm.create_embedding(new_profile)
                if vector is not None:
                    game.embedding = vector
                    self._monitor.increment(embeddings_updated=1)

            self._monitor.set_worker(
                slot,
                "working",
                game_slug=game.slug,
                game_title=game.title,
                stage="finalizing",
            )
            game.last_processed_date = self._now()
            await session.commit()

            self._monitor.increment(processed=1)
            self._monitor.log(
                "info",
                f"Processed {game.slug}",
                slot=slot,
                game_slug=game.slug,
                stage="done",
            )

    async def _worker_loop(
        self,
        *,
        slot: str,
        queue: asyncio.Queue[FinderGameItem],
    ) -> None:
        while True:
            try:
                item = queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            try:
                await self._process_game_item(slot=slot, item=item)
            except Exception as exc:  # pragma: no cover - defensive guard
                self._monitor.increment(failed=1)
                self._monitor.log(
                    "error",
                    f"Unhandled error processing {item.slug}: {exc}",
                    slot=slot,
                    game_slug=item.slug,
                )
            finally:
                self._monitor.reset_worker(slot)
                queue.task_done()

    async def _finalize_run(
        self,
        *,
        run_id: int,
        status: Literal["completed", "failed"],
        mode: str | None,
        discovered: int,
        processed: int,
        failed: int,
        error_message: str | None,
        elapsed_seconds: float = 0.0,
    ) -> None:
        async with self._session_factory() as session:
            finished_at = self._now()
            row_started_at = (
                await session.execute(select(CrawlRun.started_at).where(CrawlRun.id == run_id))
            ).scalar_one_or_none()
            if row_started_at is not None:
                started_utc = _ensure_utc(row_started_at)
                if finished_at < started_utc:
                    finished_at = started_utc + timedelta(seconds=max(0.0, elapsed_seconds))

            stmt = (
                update(CrawlRun)
                .where(CrawlRun.id == run_id)
                .values(
                    status=status,
                    mode=mode,
                    games_discovered=discovered,
                    games_processed=processed,
                    games_failed=failed,
                    error_message=error_message,
                    finished_at=finished_at,
                )
            )
            await session.execute(stmt)
            await session.commit()

    async def run_crawl(
        self,
        *,
        trigger: Literal["manual", "scheduler"] = "manual",
        limit: int | None = None,
        bypass_cooldown: bool = False,
    ) -> CrawlRunResult:
        """Execute one bounded crawl batch under single-flight protection."""
        if self._lock.locked():
            if trigger == "scheduler":
                self._monitor.log("info", "Scheduled crawl skipped: another crawl is running")
                return CrawlRunResult(
                    status="skipped",
                    trigger=trigger,
                    reason="already_running",
                )
            raise CrawlAlreadyRunningError("A crawl run is already in progress.")

        async with self._lock:
            precheck = await self._check_preconditions_and_create_run(
                trigger=trigger,
                bypass_cooldown=bypass_cooldown,
            )
            if precheck is None:
                self._monitor.log(
                    "info",
                    "Scheduled crawl skipped: active crawl run found in database",
                )
                return CrawlRunResult(
                    status="skipped",
                    trigger=trigger,
                    reason="already_running",
                )

            run_id, initial_mode, today_utc, initial_page = precheck
            run_monotonic_start = time.monotonic()
            batch_limit = max(1, limit if limit is not None else self._batch_size)
            run_mode: str | None = initial_mode
            next_page = initial_page
            discovered_count = 0
            final_status: Literal["completed", "failed"] = "failed"
            final_error: str | None = None

            self._monitor.start_run(
                run_id=run_id,
                trigger=trigger,
                mode=initial_mode,
                crawl_date=today_utc,
                current_page=initial_page,
            )
            self._monitor.log(
                "info",
                f"Started crawl run #{run_id} (trigger={trigger}, limit={batch_limit})",
            )

            try:
                batch, run_mode, _next_mode, next_page = await self._discover_batch(
                    today_utc=today_utc,
                    batch_limit=batch_limit,
                )
                discovered_count = len(batch)
                self._monitor.update_run_progress(
                    mode=run_mode,
                    current_page=next_page,
                    discovered=discovered_count,
                    queued=discovered_count,
                )

                if batch:
                    queue: asyncio.Queue[FinderGameItem] = asyncio.Queue()
                    for item in batch:
                        queue.put_nowait(item)

                    active_workers = min(self._worker_count, len(batch))
                    worker_tasks = [
                        asyncio.create_task(
                            self._worker_loop(slot=f"worker-{idx + 1}", queue=queue)
                        )
                        for idx in range(active_workers)
                    ]
                    await asyncio.gather(*worker_tasks)

                final_status = "completed"
            except asyncio.CancelledError:
                final_status = "failed"
                final_error = "Crawl cancelled"
                self._monitor.log("warning", f"Crawl run #{run_id} was cancelled")
                raise
            except Exception as exc:
                final_status = "failed"
                final_error = str(exc)
                self._monitor.log("error", f"Crawl run #{run_id} failed: {exc}")
                raise
            finally:
                counters = self._monitor.snapshot().counters
                try:
                    await self._finalize_run(
                        run_id=run_id,
                        status=final_status,
                        mode=run_mode,
                        discovered=discovered_count,
                        processed=counters.processed,
                        failed=counters.failed,
                        error_message=final_error,
                        elapsed_seconds=max(0.0, time.monotonic() - run_monotonic_start),
                    )
                finally:
                    self._monitor.finish_run(final_status, error_message=final_error)

            counters = self._monitor.snapshot().counters
            self._monitor.log(
                "info",
                f"Finished crawl run #{run_id}: processed={counters.processed}, "
                f"failed={counters.failed}, cache_hits={counters.llm_cache_hits}",
            )
            return CrawlRunResult(
                run_id=run_id,
                status=final_status,
                trigger=trigger,
                mode=run_mode,
                crawl_date=today_utc,
                current_page=next_page,
                games_discovered=discovered_count,
                games_processed=counters.processed,
                games_failed=counters.failed,
                llm_cache_hits=counters.llm_cache_hits,
                llm_calls=counters.llm_calls,
                youtube_skipped=counters.youtube_skipped,
                youtube_fetched=counters.youtube_fetched,
                embeddings_updated=counters.embeddings_updated,
            )
