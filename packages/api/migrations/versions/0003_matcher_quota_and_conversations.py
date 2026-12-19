"""The matcher's quota counters and chat memory, moved from SQLite (ADR 0018).

Chat rows are keyed by `conversation_key`, the HMAC of the Keiki conversation id
(ADR 0007, 0009), never the raw id. Every table of a conversation's rows refers
to `matcher_conversations` and goes with it (ON DELETE CASCADE), so "forget me"
and the purge delete one row and leave nothing behind. The tables are new: the
SQLite files they replace are not carried over (beta, ADR 0018).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_KEY = "matcher_conversations.conversation_key"


def _key_column() -> sa.Column:
    return sa.Column(
        "conversation_key",
        sa.Text(),
        sa.ForeignKey(_KEY, ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "matcher_quota",
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("period"),
    )
    op.create_table(
        "matcher_conversations",
        sa.Column("conversation_key", sa.Text(), nullable=False),
        sa.Column("session", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("conversation_key"),
    )
    op.create_index(
        "matcher_conversations_by_activity",
        "matcher_conversations",
        ["updated_at"],
        unique=False,
    )
    op.create_table(
        "matcher_garments",
        _key_column(),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("person_label", sa.Text(), nullable=False),
        sa.Column("class_name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "listing_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.PrimaryKeyConstraint("conversation_key", "id"),
    )
    op.create_table(
        "matcher_listings",
        _key_column(),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("garment_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("price", sa.Numeric(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("merchant", sa.Text(), nullable=True),
        sa.Column("link", sa.Text(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("conversation_key", "id"),
    )
    op.create_table(
        "matcher_messages",
        _key_column(),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    op.create_index(
        "matcher_messages_in_order",
        "matcher_messages",
        ["conversation_key", "seq"],
        unique=False,
    )
    op.create_table(
        "matcher_corrections",
        _key_column(),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("garment_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    op.create_index(
        "matcher_corrections_in_order",
        "matcher_corrections",
        ["conversation_key", "seq"],
        unique=False,
    )
    op.create_table(
        "matcher_budgets",
        _key_column(),
        sa.Column("garment_id", sa.Integer(), nullable=True),
        sa.Column("band_index", sa.Integer(), nullable=True),
        sa.Column("max_price", sa.Numeric(), nullable=True),
        sa.PrimaryKeyConstraint("conversation_key"),
    )


def downgrade() -> None:
    for table in (
        "matcher_budgets",
        "matcher_corrections",
        "matcher_messages",
        "matcher_listings",
        "matcher_garments",
        "matcher_conversations",
        "matcher_quota",
    ):
        op.drop_table(table)
