"""Store optional prompt template overrides with each user's settings."""

import sqlalchemy as sa
from alembic import op

revision = "0004_prompt_templates"
down_revision = "0003_multi_user"


def upgrade() -> None:
    columns = sa.inspect(op.get_bind()).get_columns("app_settings")
    if not any(column["name"] == "prompt_templates" for column in columns):
        op.add_column("app_settings", sa.Column("prompt_templates", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_settings", "prompt_templates")
