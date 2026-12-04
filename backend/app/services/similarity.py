from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Game

DEFAULT_SIMILAR_LIMIT = 5
_FALLBACK_CANDIDATE_POOL = 50


class SimilarGameMatch(BaseModel):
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


def _extract_summary_block(label: str, payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    parts: list[str] = []
    summary = payload.get("summary")
    if isinstance(summary, str) and summary.strip():
        parts.append(summary.strip())
    likes = payload.get("likes")
    if isinstance(likes, list):
        cleaned = [str(item).strip() for item in likes if str(item).strip()]
        if cleaned:
            parts.append(f"Likes: {'; '.join(cleaned)}")
    dislikes = payload.get("dislikes")
    if isinstance(dislikes, list):
        cleaned = [str(item).strip() for item in dislikes if str(item).strip()]
        if cleaned:
            parts.append(f"Dislikes: {'; '.join(cleaned)}")
    if not parts:
        return None
    return f"{label}: {' | '.join(parts)}"


def build_game_embedding_profile(game: Game) -> str:
    """Build a normalized text profile from title, genres, developer, description, and summaries."""
    sections: list[str] = []
    if game.title and game.title.strip():
        sections.append(f"Title: {game.title.strip()}")
    genres = [str(g).strip() for g in (game.genres or []) if str(g).strip()]
    if genres:
        sections.append(f"Genres: {', '.join(genres)}")
    if game.developer and game.developer.strip():
        sections.append(f"Developer: {game.developer.strip()}")
    if game.description and game.description.strip():
        sections.append(f"Description: {' '.join(game.description.split())}")

    for label, summary_payload in (
        ("Critic Summary", game.critic_summary),
        ("User Summary", game.user_summary),
        ("YouTube Summary", game.youtube_summary),
    ):
        block = _extract_summary_block(label, summary_payload)
        if block:
            sections.append(block)

    return "\n".join(sections)


def _jaccard_overlap(left: Iterable[str], right: Iterable[str]) -> float:
    a = {item.strip().lower() for item in left if item and item.strip()}
    b = {item.strip().lower() for item in right if item and item.strip()}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def compute_metadata_similarity_score(
    *,
    trgm_similarity: float,
    target_genres: Iterable[str],
    candidate_genres: Iterable[str],
    target_platforms: Iterable[str],
    candidate_platforms: Iterable[str],
    target_developer: str | None = None,
    candidate_developer: str | None = None,
) -> float:
    """Combine pg_trgm title similarity with genre, platform, and developer overlap."""
    genre_overlap = _jaccard_overlap(target_genres, candidate_genres)
    platform_overlap = _jaccard_overlap(target_platforms, candidate_platforms)
    dev_bonus = (
        0.1
        if target_developer
        and candidate_developer
        and target_developer.strip().lower() == candidate_developer.strip().lower()
        else 0.0
    )
    score = 0.45 * max(0.0, float(trgm_similarity)) + 0.35 * genre_overlap + 0.10 * platform_overlap
    return round(min(1.0, score + dev_bonus), 4)


def _to_match(
    game: Game,
    *,
    score: float,
    match_method: Literal["pgvector", "trgm_metadata"],
) -> SimilarGameMatch:
    return SimilarGameMatch(
        id=game.id,
        slug=game.slug,
        title=game.title,
        cover_url=game.cover_url,
        developer=game.developer,
        genres=list(game.genres or []),
        release_date=game.release_date,
        max_metascore=game.max_metascore,
        max_userscore=game.max_userscore,
        score=round(max(0.0, score), 4),
        match_method=match_method,
    )


async def find_similar_games(
    db: AsyncSession,
    game: Game,
    *,
    limit: int = DEFAULT_SIMILAR_LIMIT,
) -> list[SimilarGameMatch]:
    """Find similar games via pgvector cosine distance or pg_trgm/metadata fallback."""
    capped_limit = max(1, min(limit, DEFAULT_SIMILAR_LIMIT))

    if game.embedding is not None:
        distance_expr = Game.embedding.cosine_distance(game.embedding).label("distance")
        stmt = (
            select(Game, distance_expr)
            .where(Game.id != game.id, Game.embedding.is_not(None))
            .order_by(distance_expr.asc())
            .limit(capped_limit)
        )
        rows = (await db.execute(stmt)).all()
        if rows:
            return [
                _to_match(
                    candidate,
                    score=1.0 - float(distance),
                    match_method="pgvector",
                )
                for candidate, distance in rows
            ]

    trgm_expr = func.similarity(Game.title, game.title).label("trgm_sim")
    fallback_stmt = (
        select(Game, trgm_expr)
        .options(selectinload(Game.platforms))
        .where(Game.id != game.id)
        .order_by(trgm_expr.desc(), Game.id.asc())
        .limit(_FALLBACK_CANDIDATE_POOL)
    )
    fallback_rows = (await db.execute(fallback_stmt)).all()
    if not fallback_rows:
        return []

    target_platforms = [p.platform_slug for p in (game.platforms or [])]
    scored: list[tuple[float, Game]] = []
    for candidate, trgm_sim in fallback_rows:
        candidate_platforms = [p.platform_slug for p in (candidate.platforms or [])]
        combined = compute_metadata_similarity_score(
            trgm_similarity=float(trgm_sim or 0.0),
            target_genres=game.genres or [],
            candidate_genres=candidate.genres or [],
            target_platforms=target_platforms,
            candidate_platforms=candidate_platforms,
            target_developer=game.developer,
            candidate_developer=candidate.developer,
        )
        scored.append((combined, candidate))

    scored.sort(key=lambda item: (item[0], item[1].max_metascore or 0), reverse=True)
    return [
        _to_match(candidate, score=score, match_method="trgm_metadata")
        for score, candidate in scored[:capped_limit]
    ]
