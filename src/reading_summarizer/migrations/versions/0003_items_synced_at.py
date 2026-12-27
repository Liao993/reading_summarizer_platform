"""Remember which items still have to be written back to Notion."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.add_column("items", sa.Column("synced_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("items", "synced_at")
