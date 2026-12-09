"""Alembic environment for the shopper's Postgres schema.

Run it through `python -m coolhunter_api.entrypoints.migrate`, which hands over a
connection holding the migration lock; there is no alembic.ini or URL here.
`target_metadata` is the tables in pg_stores, so `alembic revision --autogenerate`
diffs the database against them.
"""

from alembic import context
from coolhunter_api.infrastructure.pg_stores import metadata

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError(
        "run migrations with: python -m coolhunter_api.entrypoints.migrate"
    )

context.configure(connection=connection, target_metadata=metadata)
with context.begin_transaction():
    context.run_migrations()
