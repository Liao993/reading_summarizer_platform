"""Add items, summaries and emails, and let a raw row repeat older content."""

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"


def id_column() -> sa.Column[int]:
    return sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True)


def now_column(name: str) -> sa.Column[datetime]:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def reference(name: str, target: str, *, unique: bool = False) -> sa.Column[int]:
    return sa.Column(
        name, sa.BigInteger, sa.ForeignKey(target), nullable=False, unique=unique
    )


def upgrade() -> None:
    # ADR-003: "A, B, A" needs three rows, so the newest row is always true.
    op.drop_constraint("uq_raw_items_content", "raw_items")
    op.create_index(
        "ix_raw_items_latest", "raw_items", ["source", "source_item_id", "id"]
    )
    op.create_table(
        "items",
        id_column(),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("source_item_id", sa.Text, nullable=False),
        sa.Column("url", sa.Text),
        sa.Column("title", sa.Text),
        sa.Column("has_text", sa.Boolean, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="new"),
        sa.Column("fetch_tries", sa.Integer, nullable=False, server_default="0"),
        now_column("created_at"),
        now_column("updated_at"),
        sa.UniqueConstraint("source", "source_item_id", name="uq_items_source"),
        sa.CheckConstraint(
            "status IN ('new', 'waiting', 'sent')", name="ck_items_status"
        ),
    )
    op.create_table(
        "summaries",
        id_column(),
        reference("item_id", "items.id"),
        reference("raw_item_id", "raw_items.id"),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("prompt_version", sa.Text, nullable=False),
        sa.Column("based_on", sa.Text, nullable=False),
        sa.Column("result", JSONB, nullable=False),
        sa.Column("input_tokens", sa.Integer),
        sa.Column("output_tokens", sa.Integer),
        now_column("created_at"),
        reference("run_id", "pipeline_runs.id"),
        # One summary for each version of an item and prompt, so a rerun adds none.
        sa.UniqueConstraint("raw_item_id", "prompt_version", name="uq_summaries_input"),
        sa.CheckConstraint(
            "based_on IN ('full_text', 'title_only')", name="ck_summaries_based_on"
        ),
    )
    op.create_table(
        "emails",
        id_column(),
        # Unique: an item is emailed once.
        reference("item_id", "items.id", unique=True),
        sa.Column("digest_date", sa.Date, nullable=False),
        sa.Column("digest_page_id", sa.Text),
        now_column("created_at"),
    )


def downgrade() -> None:
    op.drop_table("emails")
    op.drop_table("summaries")
    op.drop_table("items")
    op.drop_index("ix_raw_items_latest", "raw_items")
    # Fails if content has repeated since. Going back is a development step only.
    op.create_unique_constraint(
        "uq_raw_items_content",
        "raw_items",
        ["source", "source_item_id", "content_hash"],
    )
