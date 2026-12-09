"""Bring the shopper's Postgres schema up to date: `python -m coolhunter_api.entrypoints.migrate`.

Runs Alembic `upgrade head` against the unpooled URL (session-level advisory
locks and DDL don't belong on Neon's PgBouncer pooler), under a
pg_advisory_lock so containers starting together migrate one at a time.
"""

import sys
from pathlib import Path

import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import NullPool

from coolhunter_api.infrastructure.pg_stores import psycopg_url
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

_log = structlog.get_logger()

# packages/api/migrations, next to src/, when running from the checkout. An
# installed package (the image) points COOLHUNTER_MIGRATIONS_DIR at its own copy.
MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"
# Any fixed bigint works, as long as nothing else in the database uses it.
LOCK_KEY = 0x636F6F6C68756E74  # "coolhunt"


def upgrade_locked(connection: Connection, script_location: Path) -> None:
    """Run every pending migration on this connection while holding the lock."""
    connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_KEY})
    connection.commit()  # the lock is the session's; Alembic runs its own transaction
    try:
        config = Config()
        config.set_main_option("script_location", str(script_location))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        connection.commit()
    finally:
        if connection.in_transaction():
            connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
        connection.commit()


def upgrade(url: str, script_location: Path = MIGRATIONS) -> None:
    """Migrate the database at `url` (a postgres:// URL) to the latest revision."""
    engine = create_engine(psycopg_url(url), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            upgrade_locked(connection, script_location)
    finally:
        engine.dispose()


def main() -> int:
    settings = Settings()
    # a one-shot command: its log goes to stderr, its exit code says how it went
    configure_logging(settings.log_level, sys.stderr)
    url = settings.database_url_unpooled
    if url is None:
        _log.error(
            "migrate_missing_database_url",
            set_one_of=[
                "COOLHUNTER_DATABASE_URL_UNPOOLED",
                "COOLHUNTER_STORAGE_DATABASE_URL_UNPOOLED",
                "DATABASE_URL_UNPOOLED",
            ],
        )
        return 2
    upgrade(url.get_secret_value(), settings.migrations_dir or MIGRATIONS)
    _log.info("database_schema_up_to_date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
