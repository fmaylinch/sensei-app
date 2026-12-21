"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "words",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("surface", sa.String(length=120), nullable=False),
        sa.Column("reading", sa.String(length=120), nullable=False),
        sa.Column("meaning", sa.String(length=400), nullable=False),
        sa.Column("pos", sa.String(length=80), nullable=False),
        sa.Column("practice_count", sa.Integer(), nullable=False),
        sa.Column("last_practiced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("surface", name="uq_words_surface"),
    )
    op.create_index("ix_words_surface", "words", ["surface"])

    op.create_table(
        "grammar_points",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("pattern", sa.String(length=240), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("example", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("practice_count", sa.Integer(), nullable=False),
        sa.Column("last_practiced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("name", name="uq_grammar_name"),
    )
    op.create_index("ix_grammar_points_name", "grammar_points", ["name"])

    op.create_table(
        "app_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("furigana_default", sa.Boolean(), nullable=False),
        sa.Column("politeness_hint_default", sa.Boolean(), nullable=False),
        sa.Column("grammar_hint_default", sa.Boolean(), nullable=False),
        sa.Column("direction_mode", sa.String(length=32), nullable=False),
        sa.Column("politeness_style", sa.String(length=32), nullable=False),
        sa.Column("new_words_min", sa.Integer(), nullable=False),
        sa.Column("new_words_max", sa.Integer(), nullable=False),
        sa.Column("llm_model_override", sa.String(length=160), nullable=True),
        sa.Column("last_direction", sa.String(length=32), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_index("ix_grammar_points_name", table_name="grammar_points")
    op.drop_table("grammar_points")
    op.drop_index("ix_words_surface", table_name="words")
    op.drop_table("words")
