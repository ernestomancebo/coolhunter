"""The shopper's tables: profiles, conversations and their messages, colour studies.

Every row is keyed by user_key, the HMAC of the Clerk user id. Generated with
`alembic revision --autogenerate` from the tables in infrastructure/pg_stores.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "colour_studies",
        sa.Column("user_key", sa.Text(), nullable=False),
        sa.Column("study", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_key"),
    )
    op.create_table(
        "conversations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_key", sa.Text(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("seq"),
    )
    op.create_index(
        "conversations_by_activity", "conversations", ["updated_at"], unique=False
    )
    op.create_index(
        "conversations_by_user",
        "conversations",
        ["user_key", sa.literal_column("updated_at DESC"), "seq"],
        unique=False,
    )
    op.create_table(
        "profiles",
        sa.Column("user_key", sa.Text(), nullable=False),
        sa.Column("profile", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_key"),
    )
    op.create_table(
        "conversation_messages",
        sa.Column("conversation_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_key", sa.Text(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("parts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("conversation_id", "id"),
    )
    op.create_index(
        "conversation_messages_in_order",
        "conversation_messages",
        ["conversation_id", "seq"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("conversation_messages_in_order", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_table("profiles")
    op.drop_index("conversations_by_user", table_name="conversations")
    op.drop_index("conversations_by_activity", table_name="conversations")
    op.drop_table("conversations")
    op.drop_table("colour_studies")
