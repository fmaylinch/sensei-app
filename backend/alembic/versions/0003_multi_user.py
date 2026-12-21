"""multi-user isolation and personal API tokens

Revision ID: 0003_multi_user
Revises: 0002_practice_queue
Create Date: 2026-12-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_multi_user"
down_revision: Union[str, None] = "0002_practice_queue"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("words", sa.Column("user_id", sa.String(length=64), nullable=True))
    op.add_column("grammar_points", sa.Column("user_id", sa.String(length=64), nullable=True))
    op.add_column("practice_queue", sa.Column("user_id", sa.String(length=64), nullable=True))
    op.add_column("app_settings", sa.Column("user_id", sa.String(length=64), nullable=True))

    op.execute("UPDATE words SET user_id = 'legacy' WHERE user_id IS NULL OR user_id = ''")
    op.execute("UPDATE grammar_points SET user_id = 'legacy' WHERE user_id IS NULL OR user_id = ''")
    op.execute("UPDATE practice_queue SET user_id = 'legacy' WHERE user_id IS NULL OR user_id = ''")
    op.execute("UPDATE app_settings SET user_id = 'legacy' WHERE user_id IS NULL OR user_id = ''")

    op.alter_column("words", "user_id", nullable=False)
    op.alter_column("grammar_points", "user_id", nullable=False)
    op.alter_column("practice_queue", "user_id", nullable=False)
    op.alter_column("app_settings", "user_id", nullable=False)

    op.drop_constraint("uq_words_surface", "words", type_="unique")
    op.drop_constraint("uq_grammar_name", "grammar_points", type_="unique")
    op.create_unique_constraint("uq_words_user_surface", "words", ["user_id", "surface"])
    op.create_unique_constraint("uq_grammar_user_name", "grammar_points", ["user_id", "name"])
    op.create_unique_constraint("uq_app_settings_user_id", "app_settings", ["user_id"])

    op.create_index("ix_words_user_id", "words", ["user_id"])
    op.create_index("ix_grammar_points_user_id", "grammar_points", ["user_id"])
    op.create_index("ix_practice_queue_user_id", "practice_queue", ["user_id"])
    op.create_index("ix_app_settings_user_id", "app_settings", ["user_id"])

    op.create_table(
        "user_api_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("token_prefix", sa.String(length=24), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_user_api_tokens_hash"),
    )
    op.create_index("ix_user_api_tokens_user_id", "user_api_tokens", ["user_id"])
    op.create_index("ix_user_api_tokens_token_hash", "user_api_tokens", ["token_hash"])


def downgrade() -> None:
    op.drop_index("ix_user_api_tokens_token_hash", table_name="user_api_tokens")
    op.drop_index("ix_user_api_tokens_user_id", table_name="user_api_tokens")
    op.drop_table("user_api_tokens")
    op.drop_index("ix_app_settings_user_id", table_name="app_settings")
    op.drop_index("ix_practice_queue_user_id", table_name="practice_queue")
    op.drop_index("ix_grammar_points_user_id", table_name="grammar_points")
    op.drop_index("ix_words_user_id", table_name="words")
    op.drop_constraint("uq_app_settings_user_id", "app_settings", type_="unique")
    op.drop_constraint("uq_grammar_user_name", "grammar_points", type_="unique")
    op.drop_constraint("uq_words_user_surface", "words", type_="unique")
    op.create_unique_constraint("uq_words_surface", "words", ["surface"])
    op.create_unique_constraint("uq_grammar_name", "grammar_points", ["name"])
    op.drop_column("app_settings", "user_id")
    op.drop_column("practice_queue", "user_id")
    op.drop_column("grammar_points", "user_id")
    op.drop_column("words", "user_id")
