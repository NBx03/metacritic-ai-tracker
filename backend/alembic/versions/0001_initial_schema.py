"""initial schema with games, game_platforms, crawl_state, crawl_runs

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-04 00:42:00.000000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "games",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("cover_url", sa.Text(), nullable=True),
        sa.Column("developer", sa.String(length=255), nullable=True),
        sa.Column(
            "genres",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("video_url", sa.Text(), nullable=True),
        sa.Column("max_metascore", sa.SmallInteger(), nullable=True),
        sa.Column("max_userscore", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column("critic_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("critic_summary_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "critic_reviews_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "critic_summary_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("user_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("user_summary_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "user_reviews_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "user_summary_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("youtube_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("youtube_summary_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "youtube_summary_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("youtube_video_url", sa.Text(), nullable=True),
        sa.Column("youtube_video_title", sa.String(length=512), nullable=True),
        sa.Column("youtube_video_views", sa.BigInteger(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=1536), nullable=True),
        sa.Column("last_processed_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_games")),
    )
    op.create_index(op.f("ix_games_slug"), "games", ["slug"], unique=True)
    op.create_index(
        "ix_games_title_trgm",
        "games",
        ["title"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )

    op.create_table(
        "game_platforms",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("game_id", sa.BigInteger(), nullable=False),
        sa.Column("platform_name", sa.String(length=128), nullable=False),
        sa.Column("platform_slug", sa.String(length=128), nullable=False),
        sa.Column("metascore", sa.SmallInteger(), nullable=True),
        sa.Column("userscore", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.ForeignKeyConstraint(
            ["game_id"],
            ["games.id"],
            name=op.f("fk_game_platforms_game_id_games"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_game_platforms")),
        sa.UniqueConstraint(
            "game_id",
            "platform_slug",
            name="uq_game_platforms_game_id_platform_slug",
        ),
    )
    op.create_index(op.f("ix_game_platforms_game_id"), "game_platforms", ["game_id"], unique=False)

    op.create_table(
        "crawl_state",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("crawl_date", sa.Date(), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("current_page", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crawl_state")),
    )

    op.create_table(
        "crawl_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=True),
        sa.Column("games_discovered", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("games_processed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("games_failed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crawl_runs")),
    )


def downgrade() -> None:
    op.drop_table("crawl_runs")
    op.drop_table("crawl_state")
    op.drop_index(op.f("ix_game_platforms_game_id"), table_name="game_platforms")
    op.drop_table("game_platforms")
    op.drop_index("ix_games_title_trgm", table_name="games")
    op.drop_index(op.f("ix_games_slug"), table_name="games")
    op.drop_table("games")
