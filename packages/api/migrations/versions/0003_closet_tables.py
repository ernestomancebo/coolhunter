"""Closet tables: garments and each person's closet settings.

Rows are keyed by the HMAC of the Clerk user id, never the raw id. The garment
record is JSONB; the columns beside it are what the queries filter and lock on.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-26
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "closet_garments",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("user_key", sa.Text(), nullable=False),
        sa.Column("reading", sa.Text(), nullable=False),
        sa.Column(
            "attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("garment", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True)),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "closet_garments_by_user", "closet_garments", ["user_key", "created_at"]
    )
    op.create_index(
        "closet_garments_by_reading", "closet_garments", ["reading", "queued_at"]
    )
    op.create_table(
        "closet_settings",
        sa.Column("user_key", sa.Text(), primary_key=True),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("reserved_on", sa.Date()),
        sa.Column(
            "reserved_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("closet_settings")
    op.drop_table("closet_garments")
