from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    cover_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    developer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    genres: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_metascore: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    max_userscore: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)

    # Cached AI summaries + input SHA-256 hashes + metadata
    critic_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    critic_summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    critic_reviews_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    critic_summary_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default=text("'pending'")
    )

    user_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    user_summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_reviews_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    user_summary_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default=text("'pending'")
    )

    youtube_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    youtube_summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    youtube_summary_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default=text("'pending'")
    )

    # Selected YouTube let's play video metadata
    youtube_video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    youtube_video_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    youtube_video_views: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # Semantic search embedding (openai/text-embedding-3-small -> 1536 dims)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)

    last_processed_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    platforms: Mapped[list["GamePlatform"]] = relationship(
        back_populates="game",
        cascade="all, delete-orphan",
        order_by="GamePlatform.id",
    )

    __table_args__ = (
        Index(
            "ix_games_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )


class GamePlatform(Base):
    __tablename__ = "game_platforms"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    game_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("games.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform_name: Mapped[str] = mapped_column(String(128), nullable=False)
    platform_slug: Mapped[str] = mapped_column(String(128), nullable=False)
    metascore: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    userscore: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)

    game: Mapped["Game"] = relationship(back_populates="platforms")

    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "platform_slug",
            name="uq_game_platforms_game_id_platform_slug",
        ),
    )


class CrawlState(Base):
    __tablename__ = "crawl_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    crawl_date: Mapped[date] = mapped_column(Date, nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    current_page: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    games_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    games_processed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    games_failed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
