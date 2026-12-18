"""The model-led shopper's memory: LangGraph's checkpointer and store tables.

The DDL is the final state of langgraph-checkpoint-postgres 3.3 (`PostgresSaver`
and `PostgresStore` migrations), written out here so that the schema changes
only through Alembic (ADR 0012) and never from the API's start-up, and so a
library upgrade cannot alter the database unseen. Indexes are plain `CREATE
INDEX`, not `CONCURRENTLY`, which cannot run in a migration's transaction; the
tables are new and empty. The two version tables are filled to the library's
last version, so its own `setup()` finds nothing left to run.

Rows are keyed by the HMAC of the Clerk user id, never the raw id: the
checkpointer's `thread_id` and the store's namespace both carry `user_key`.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# the last version of each library migration list
_SAVER_VERSION = 9
_STORE_VERSION = 3

_UPGRADE = [
    "CREATE TABLE checkpoint_migrations (v INTEGER PRIMARY KEY)",
    """CREATE TABLE checkpoints (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        parent_checkpoint_id TEXT,
        type TEXT,
        checkpoint JSONB NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
    )""",
    """CREATE TABLE checkpoint_blobs (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL,
        version TEXT NOT NULL,
        type TEXT NOT NULL,
        blob BYTEA,
        PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
    )""",
    """CREATE TABLE checkpoint_writes (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        channel TEXT NOT NULL,
        type TEXT,
        blob BYTEA NOT NULL,
        task_path TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
    )""",
    "CREATE INDEX checkpoints_thread_id_idx ON checkpoints(thread_id)",
    "CREATE INDEX checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id)",
    "CREATE INDEX checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id)",
    f"INSERT INTO checkpoint_migrations (v) SELECT generate_series(0, {_SAVER_VERSION})",
    "CREATE TABLE store_migrations (v INTEGER PRIMARY KEY)",
    """CREATE TABLE store (
        prefix text NOT NULL,
        key text NOT NULL,
        value jsonb NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
        expires_at TIMESTAMP WITH TIME ZONE,
        ttl_minutes INT,
        PRIMARY KEY (prefix, key)
    )""",
    "CREATE INDEX store_prefix_idx ON store USING btree (prefix text_pattern_ops)",
    "CREATE INDEX idx_store_expires_at ON store (expires_at) WHERE expires_at IS NOT NULL",
    f"INSERT INTO store_migrations (v) SELECT generate_series(0, {_STORE_VERSION})",
]

_DOWNGRADE = [
    "DROP TABLE store",
    "DROP TABLE store_migrations",
    "DROP TABLE checkpoint_writes",
    "DROP TABLE checkpoint_blobs",
    "DROP TABLE checkpoints",
    "DROP TABLE checkpoint_migrations",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
