"""Bring the shopper's Postgres schema up to date: `python -m coolhunter_api.entrypoints.migrate`.

Runs Alembic `upgrade head` against the unpooled URL (session-level advisory
locks and DDL don't belong on Neon's PgBouncer pooler), under a
pg_advisory_lock so containers starting together migrate one at a time.
"""

import os
import sys
from collections.abc import Callable, MutableMapping
from contextlib import suppress
from pathlib import Path

import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import NullPool

from coolhunter_api.entrypoints import telemetry
from coolhunter_api.entrypoints.cold_start import BOOT_EPOCH
from coolhunter_api.infrastructure.pg_stores import psycopg_url
from coolhunter_api.platform.flush import ExportFlush, flush_logfire
from coolhunter_api.platform.logging import configure_logging, should_export_logs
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


def _nothing() -> None:
    return None


def _configure_logs(
    settings: Settings, environ: MutableMapping[str, str]
) -> Callable[[], None]:
    """Stderr JSON always. In the shopper container (BOOT_EPOCH set) the events also go
    to Logfire when the flag and a write credential are both present, as component
    "migration". Returns the flush to run when the migration is over."""
    # a one-shot command: its log goes to stderr, its exit code says how it went
    if BOOT_EPOCH not in environ:
        configure_logging(settings.log_level, sys.stderr)
        return _nothing
    export = False  # Logfire trouble never stops the migration
    with suppress(Exception):
        telemetry.configure_logfire(settings, environ)
        export = should_export_logs(settings)
    structlog.contextvars.bind_contextvars(component="migration")
    configure_logging(settings.log_level, sys.stderr, export=export)
    if not export:
        return _nothing
    return ExportFlush(settings.logfire_flush_timeout_seconds, flush=flush_logfire)


def _migrate(settings: Settings) -> int:
    url = settings.database_url_unpooled
    if url is None:
        _log.error("migrate_missing_database_url")
        return 2
    try:
        upgrade(url.get_secret_value(), settings.migrations_dir or MIGRATIONS)
    except Exception as exc:
        # the class only: the message and traceback may carry the database URL
        _log.error("migration_failed", error_type=type(exc).__name__)
        raise
    _log.info("database_schema_up_to_date")
    return 0


def main() -> int:
    settings = Settings()
    flush = _configure_logs(settings, os.environ)
    try:
        return _migrate(settings)
    finally:
        flush()  # bounded and never raises: the migration's outcome stands


if __name__ == "__main__":
    sys.exit(main())
