"""Create raw_items and pipeline_runs."""

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None


def id_column() -> sa.Column[int]:
    return sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True)


def now_column(name: str) -> sa.Column[datetime]:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.create_table(
        "pipeline_runs",
        id_column(),
        sa.Column("job", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        now_column("started_at"),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("rows_read", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows_added", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_type", sa.Text),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_pipeline_runs_status",
        ),
    )
    op.create_table(
        "raw_items",
        id_column(),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("source_item_id", sa.Text, nullable=False),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        now_column("received_at"),
        sa.Column(
            "run_id", sa.BigInteger, sa.ForeignKey("pipeline_runs.id"), nullable=False
        ),
        sa.UniqueConstraint(
            "source", "source_item_id", "content_hash", name="uq_raw_items_content"
        ),
    )


def downgrade() -> None:
    op.drop_table("raw_items")
    op.drop_table("pipeline_runs")
