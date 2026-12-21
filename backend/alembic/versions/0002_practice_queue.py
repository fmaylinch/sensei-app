"""practice queue and generation mode

Revision ID: 0002_practice_queue
Revises: 0001_initial
Create Date: 2026-12-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_practice_queue"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        sa.Column("generation_mode", sa.String(length=32), nullable=False, server_default="auto"),
    )
    op.create_table(
        "practice_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("direction", sa.String(length=32), nullable=False),
        sa.Column("japanese", sa.Text(), nullable=False),
        sa.Column("english", sa.Text(), nullable=False),
        sa.Column("politeness", sa.String(length=16), nullable=False),
        sa.Column("tokens", sa.JSON(), nullable=False),
        sa.Column("grammar_name", sa.String(length=160), nullable=True),
        sa.Column("grammar_pattern", sa.String(length=240), nullable=True),
        sa.Column("known_word_ids", sa.JSON(), nullable=False),
        sa.Column("known_word_terms", sa.JSON(), nullable=False),
        sa.Column("new_words", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("practice_queue")
    op.drop_column("app_settings", "generation_mode")
