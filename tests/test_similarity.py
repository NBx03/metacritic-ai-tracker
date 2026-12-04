from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Game, GamePlatform
from app.db.session import engine
from app.services.similarity import (
    build_game_embedding_profile,
    compute_metadata_similarity_score,
    find_similar_games,
)


def test_build_game_embedding_profile() -> None:
    game = Game(
        slug="elden-ring",
        title="Elden Ring",
        developer="FromSoftware",
        genres=["Action RPG", "Open World"],
        description="A vast dark fantasy action RPG.",
        critic_summary={
            "likes": ["Боевая система", "Исследование мира"],
            "dislikes": ["Высокий порог входа"],
            "summary": "Шедевр от FromSoftware.",
        },
    )
    profile = build_game_embedding_profile(game)
    assert "Title: Elden Ring" in profile
    assert "Genres: Action RPG, Open World" in profile
    assert "Developer: FromSoftware" in profile
    assert "A vast dark fantasy action RPG." in profile
    assert "Шедевр от FromSoftware." in profile


def test_compute_metadata_similarity_score() -> None:
    high = compute_metadata_similarity_score(
        trgm_similarity=0.6,
        target_genres=["Action RPG", "Open World"],
        candidate_genres=["Action RPG", "Open World"],
        target_platforms=["pc", "ps5"],
        candidate_platforms=["pc", "ps5"],
        target_developer="FromSoftware",
        candidate_developer="FromSoftware",
    )
    low = compute_metadata_similarity_score(
        trgm_similarity=0.1,
        target_genres=["Action RPG", "Open World"],
        candidate_genres=["Racing"],
        target_platforms=["pc", "ps5"],
        candidate_platforms=["switch"],
        target_developer="FromSoftware",
        candidate_developer="Other Studio",
    )
    assert high > low
    assert 0.0 <= low <= 1.0
    assert 0.0 <= high <= 1.0


def _unit_vec(index: int, dim: int = 1536) -> list[float]:
    vec = [0.0] * dim
    vec[index] = 1.0
    return vec


async def test_find_similar_games_pgvector_and_trgm_fallback() -> None:
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            g_target = Game(
                slug="sim-test-elden-ring",
                title="SimTest Elden Ring",
                developer="FromSoftware",
                genres=["Action RPG", "Souls-like"],
                embedding=_unit_vec(0),
                platforms=[GamePlatform(platform_name="PC", platform_slug="pc")],
            )
            g_close = Game(
                slug="sim-test-dark-souls",
                title="SimTest Dark Souls III",
                developer="FromSoftware",
                genres=["Action RPG", "Souls-like"],
                embedding=[0.9, 0.43588989] + [0.0] * 1534,
                platforms=[GamePlatform(platform_name="PC", platform_slug="pc")],
            )
            g_far = Game(
                slug="sim-test-tetris",
                title="SimTest Tetris Effect",
                developer="Monstars",
                genres=["Puzzle"],
                embedding=_unit_vec(10),
                platforms=[GamePlatform(platform_name="Switch", platform_slug="switch")],
            )
            g_no_vec = Game(
                slug="sim-test-elden-ring-dlc",
                title="SimTest Elden Ring Shadow",
                developer="FromSoftware",
                genres=["Action RPG", "Souls-like"],
                embedding=None,
                platforms=[GamePlatform(platform_name="PC", platform_slug="pc")],
            )

            session.add_all([g_target, g_close, g_far, g_no_vec])
            await session.flush()

            # 1. pgvector path (excludes self, ranks g_close ahead of g_far)
            vec_matches = await find_similar_games(session, g_target, limit=5)
            assert vec_matches
            assert all(m.id != g_target.id for m in vec_matches)
            assert vec_matches[0].match_method == "pgvector"
            assert vec_matches[0].slug == "sim-test-dark-souls"

            # 2. Fallback path when target game has no embedding
            fallback_matches = await find_similar_games(session, g_no_vec, limit=5)
            assert fallback_matches
            assert all(m.id != g_no_vec.id for m in fallback_matches)
            assert fallback_matches[0].match_method == "trgm_metadata"
            assert fallback_matches[0].slug == "sim-test-elden-ring"
        finally:
            await session.close()
            await trans.rollback()
