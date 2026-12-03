from app.db import Base, CrawlRun, CrawlState, Game, GamePlatform


def test_models_registered_in_metadata() -> None:
    tables = set(Base.metadata.tables.keys())
    assert {"games", "game_platforms", "crawl_state", "crawl_runs"} <= tables


def test_game_platforms_unique_constraint_defined() -> None:
    constraints = {c.name for c in GamePlatform.__table__.constraints if c.name}
    assert "uq_game_platforms_game_id_platform_slug" in constraints


def test_games_trgm_index_defined() -> None:
    indexes = {idx.name for idx in Game.__table__.indexes}
    assert "ix_games_title_trgm" in indexes
    assert "ix_games_slug" in indexes


def test_crawl_models_columns() -> None:
    assert "crawl_date" in CrawlState.__table__.columns
    assert "mode" in CrawlState.__table__.columns
    assert "current_page" in CrawlState.__table__.columns
    assert "games_discovered" in CrawlRun.__table__.columns
    assert "games_processed" in CrawlRun.__table__.columns
    assert "games_failed" in CrawlRun.__table__.columns
