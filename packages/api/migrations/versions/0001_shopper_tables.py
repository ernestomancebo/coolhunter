"""The shopper's tables: profiles, threads and their messages, colour studies.

Every row is keyed by user_key, the HMAC of the Clerk user id.

Revision ID: 0001
Revises:
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

_AT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("user_key", sa.Text, primary_key=True),
        sa.Column("profile", JSONB, nullable=False),
        sa.Column("updated_at", _AT, nullable=False),
    )
    op.create_table(
        "threads",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("user_key", sa.Text, nullable=False),
        sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False, unique=True),
        sa.Column("title", sa.Text),
        sa.Column("archived", sa.Boolean, nullable=False),
        sa.Column("created_at", _AT, nullable=False),
        sa.Column("updated_at", _AT, nullable=False),
    )
    op.create_index(
        "threads_by_user",
        "threads",
        ["user_key", sa.text("updated_at DESC"), "seq"],
    )
    op.create_index("threads_by_activity", "threads", ["updated_at"])
    op.create_table(
        "thread_messages",
        sa.Column(
            "thread_id",
            sa.Text,
            sa.ForeignKey("threads.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("user_key", sa.Text, nullable=False),
        sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("parts", JSONB, nullable=False),
        sa.Column("created_at", _AT, nullable=False),
    )
    op.create_index("thread_messages_in_order", "thread_messages", ["thread_id", "seq"])
    op.create_table(
        "colour_studies",
        sa.Column("user_key", sa.Text, primary_key=True),
        sa.Column("study", JSONB, nullable=False),
        sa.Column("updated_at", _AT, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("colour_studies")
    op.drop_table("thread_messages")
    op.drop_table("threads")
    op.drop_table("profiles")
