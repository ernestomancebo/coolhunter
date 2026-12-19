"""Alembic environment for the shopper's Postgres schema.

Run it through `python -m coolhunter_api.entrypoints.migrate`, which hands over a
connection holding the migration lock; there is no alembic.ini or URL here.
`target_metadata` is the tables in pg_stores and pg_matcher_stores, so
`alembic revision --autogenerate` diffs the database against them.
"""

from alembic import context
from coolhunter_api.infrastructure import pg_matcher_stores, pg_stores

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError(
        "run migrations with: python -m coolhunter_api.entrypoints.migrate"
    )

context.configure(
    connection=connection,
    target_metadata=[pg_stores.metadata, pg_matcher_stores.metadata],
)
with context.begin_transaction():
    context.run_migrations()
