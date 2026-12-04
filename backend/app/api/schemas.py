from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.monitor import CrawlMonitorSnapshot


class PlatformScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    platform_name: str
    platform_slug: str
    metascore: int | None = None
    userscore: Decimal | None = None


class GameListItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    title: str
    cover_url: str | None = None
    developer: str | None = None
    genres: list[str] = Field(default_factory=list)
    release_date: date | None = None
    max_metascore: int | None = None
    max_userscore: Decimal | None = None
    critic_summary_status: str
    user_summary_status: str
    youtube_summary_status: str
    platforms: list[PlatformScoreOut] = Field(default_factory=list)


class GameListResponse(BaseModel):
    items: list[GameListItemOut]
    total: int
    page: int
    page_size: int


class PlatformFilterItemOut(BaseModel):
    platform_slug: str
    platform_name: str
    games_count: int


class SimilarGameOut(BaseModel):
    id: int
    slug: str
    title: str
    cover_url: str | None = None
    developer: str | None = None
    genres: list[str] = Field(default_factory=list)
    release_date: date | None = None
    max_metascore: int | None = None
    max_userscore: Decimal | None = None
    score: float
    match_method: Literal["pgvector", "trgm_metadata"]


class GameDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    title: str
    cover_url: str | None = None
    developer: str | None = None
    genres: list[str] = Field(default_factory=list)
    description: str | None = None
    release_date: date | None = None
    video_url: str | None = None
    max_metascore: int | None = None
    max_userscore: Decimal | None = None
    critic_summary: dict[str, Any] | None = None
    critic_reviews_count: int = 0
    critic_summary_status: str
    user_summary: dict[str, Any] | None = None
    user_reviews_count: int = 0
    user_summary_status: str
    youtube_summary: dict[str, Any] | None = None
    youtube_summary_status: str
    youtube_video_url: str | None = None
    youtube_video_title: str | None = None
    youtube_video_views: int | None = None
    last_processed_date: datetime | None = None
    created_at: datetime
    updated_at: datetime
    platforms: list[PlatformScoreOut] = Field(default_factory=list)
    similar_games: list[SimilarGameOut] = Field(default_factory=list)


class CrawlRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    trigger: str
    mode: str | None = None
    games_discovered: int
    games_processed: int
    games_failed: int
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class CooldownStatusOut(BaseModel):
    active: bool
    retry_after_seconds: int = 0


class CrawlerStatusResponse(BaseModel):
    monitor: CrawlMonitorSnapshot
    recent_runs: list[CrawlRunOut] = Field(default_factory=list)
    cooldown: CooldownStatusOut
    next_scheduled_run_at: datetime | None = None


class CrawlerTriggerResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
    message: str
    limit: int
