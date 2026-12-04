from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.schemas import (
    GameDetailOut,
    GameListItemOut,
    GameListResponse,
    PlatformFilterItemOut,
    SimilarGameOut,
)
from app.core.config import settings
from app.db.models import Game, GamePlatform
from app.db.session import get_db
from app.services.covers import get_or_fetch_cover
from app.services.similarity import find_similar_games

router = APIRouter(prefix="/api", tags=["games"])


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/games", response_model=GameListResponse)
async def list_games(
    q: str | None = Query(default=None, max_length=200, description="Search by game title"),
    platform: str | None = Query(
        default=None, max_length=128, description="Filter by platform_slug"
    ),
    sort_by: Literal["metascore", "userscore", "release_date"] = Query(default="metascore"),
    sort_order: Literal["desc", "asc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> GameListResponse:
    filters = []
    cleaned_query = q.strip() if q else ""
    if cleaned_query:
        filters.append(Game.title.ilike(f"%{_escape_like(cleaned_query)}%", escape="\\"))

    cleaned_platform = platform.strip() if platform else ""

    count_stmt = select(func.count(Game.id)).select_from(Game)
    items_stmt = select(Game).options(selectinload(Game.platforms))

    if cleaned_platform:
        join_cond = (GamePlatform.game_id == Game.id) & (
            GamePlatform.platform_slug == cleaned_platform
        )
        count_stmt = count_stmt.join(GamePlatform, join_cond)
        items_stmt = items_stmt.join(GamePlatform, join_cond)

        if sort_by == "metascore":
            sort_col = GamePlatform.metascore
        elif sort_by == "userscore":
            sort_col = func.coalesce(GamePlatform.userscore, Game.max_userscore)
        else:
            sort_col = Game.release_date
    else:
        if sort_by == "metascore":
            sort_col = Game.max_metascore
        elif sort_by == "userscore":
            sort_col = Game.max_userscore
        else:
            sort_col = Game.release_date

    if filters:
        count_stmt = count_stmt.where(*filters)
        items_stmt = items_stmt.where(*filters)

    total = int((await db.execute(count_stmt)).scalar_one() or 0)

    primary_order = (
        sort_col.asc().nullslast() if sort_order == "asc" else sort_col.desc().nullslast()
    )
    tie_breaker = Game.id.asc() if sort_order == "asc" else Game.id.desc()
    offset = (page - 1) * page_size

    items_stmt = items_stmt.order_by(primary_order, tie_breaker).offset(offset).limit(page_size)
    games = list((await db.execute(items_stmt)).scalars().all())

    return GameListResponse(
        items=[GameListItemOut.model_validate(game) for game in games],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/platforms", response_model=list[PlatformFilterItemOut])
async def list_platforms(db: AsyncSession = Depends(get_db)) -> list[PlatformFilterItemOut]:
    games_count = func.count(func.distinct(GamePlatform.game_id)).label("games_count")
    stmt = (
        select(
            GamePlatform.platform_slug,
            func.min(GamePlatform.platform_name).label("platform_name"),
            games_count,
        )
        .group_by(GamePlatform.platform_slug)
        .order_by(games_count.desc(), GamePlatform.platform_slug.asc())
    )
    rows = (await db.execute(stmt)).all()
    return [
        PlatformFilterItemOut(
            platform_slug=row.platform_slug,
            platform_name=row.platform_name,
            games_count=int(row.games_count),
        )
        for row in rows
    ]


@router.get("/games/{slug}", response_model=GameDetailOut)
async def get_game_detail(
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> GameDetailOut:
    stmt = select(Game).options(selectinload(Game.platforms)).where(Game.slug == slug)
    game = (await db.execute(stmt)).scalar_one_or_none()
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found")

    similar = await find_similar_games(db, game, limit=5)
    detail = GameDetailOut.model_validate(game)
    detail.similar_games = [SimilarGameOut.model_validate(m.model_dump()) for m in similar]
    return detail


@router.get("/games/{slug}/cover")
async def get_game_cover(
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    stmt = select(Game.cover_url).where(Game.slug == slug)
    cover_url = (await db.execute(stmt)).scalar_one_or_none()
    if not cover_url:
        raise HTTPException(status_code=404, detail="Cover not found")

    result = await get_or_fetch_cover(cover_url, cache_dir=Path(settings.COVERS_CACHE_DIR))
    if result is None:
        raise HTTPException(status_code=404, detail="Cover unavailable")

    file_path, media_type = result
    return FileResponse(
        path=file_path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=604800"},
    )
