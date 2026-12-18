"""The migrate entrypoint: Alembic upgrade head under a Postgres advisory lock."""

from unittest.mock import MagicMock

import pytest
import structlog.testing


def _sql(call):
    return str(call.args[0])


def test_the_upgrade_runs_inside_the_advisory_lock(monkeypatch):
    from coolhunter_api.entrypoints import migrate

    events = []
    connection = MagicMock()
    connection.execute.side_effect = lambda sql, params=None: events.append(
        (str(sql), params)
    )
    connection.in_transaction.return_value = False

    def upgrade(config, revision):
        assert config.attributes["connection"] is connection
        events.append(("upgrade", revision))

    monkeypatch.setattr(migrate.command, "upgrade", upgrade)
    migrate.upgrade_locked(connection, migrate.MIGRATIONS)

    lock = ("SELECT pg_advisory_lock(:key)", {"key": migrate.LOCK_KEY})
    unlock = ("SELECT pg_advisory_unlock(:key)", {"key": migrate.LOCK_KEY})
    assert events == [lock, ("upgrade", "head"), unlock]


def test_the_lock_is_released_when_the_upgrade_fails(monkeypatch):
    from coolhunter_api.entrypoints import migrate

    connection = MagicMock()
    connection.in_transaction.return_value = True

    def upgrade(config, revision):
        raise RuntimeError("migration failed")

    monkeypatch.setattr(migrate.command, "upgrade", upgrade)
    with pytest.raises(RuntimeError):
        migrate.upgrade_locked(connection, migrate.MIGRATIONS)

    sql = [_sql(call) for call in connection.execute.call_args_list]
    assert sql == ["SELECT pg_advisory_lock(:key)", "SELECT pg_advisory_unlock(:key)"]
    connection.rollback.assert_called()


def test_main_migrates_the_unpooled_url(clean_env, monkeypatch):
    from coolhunter_api.entrypoints import migrate

    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        clean_env.delenv(name, raising=False)
    clean_env.setenv("COOLHUNTER_DATABASE_URL", "postgresql://u:p@pooler.example/db")
    clean_env.setenv(
        "COOLHUNTER_DATABASE_URL_UNPOOLED", "postgresql://u:p@direct.example/db"
    )
    seen = []
    monkeypatch.setattr(
        migrate,
        "upgrade",
        lambda url, script_location: seen.append((url, script_location)),
    )

    assert migrate.main() == 0
    assert seen == [("postgresql://u:p@direct.example/db", migrate.MIGRATIONS)]


def test_main_reads_the_migrations_from_the_configured_directory(
    clean_env, monkeypatch, tmp_path
):
    # The image installs the package into site-packages, away from packages/api,
    # so it copies the migrations elsewhere and points COOLHUNTER_MIGRATIONS_DIR there.
    from coolhunter_api.entrypoints import migrate

    clean_env.setenv(
        "COOLHUNTER_DATABASE_URL_UNPOOLED", "postgresql://u:p@direct.example/db"
    )
    clean_env.setenv("COOLHUNTER_MIGRATIONS_DIR", str(tmp_path))
    monkeypatch.setattr(migrate, "configure_logging", lambda *args: None)
    seen = []
    monkeypatch.setattr(
        migrate, "upgrade", lambda url, script_location: seen.append(script_location)
    )

    assert migrate.main() == 0
    assert seen == [tmp_path]


def test_main_refuses_without_an_unpooled_url(clean_env, monkeypatch):
    from coolhunter_api.entrypoints import migrate

    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        clean_env.delenv(name, raising=False)
    clean_env.setenv("COOLHUNTER_DATABASE_URL", "postgresql://u:p@pooler.example/db")
    monkeypatch.setattr(migrate, "upgrade", MagicMock())
    monkeypatch.setattr(migrate, "configure_logging", lambda *args: None)

    with structlog.testing.capture_logs() as logs:
        assert migrate.main() == 2
    migrate.upgrade.assert_not_called()
    assert logs[0]["event"] == "migrate_missing_database_url"
    assert "DATABASE_URL_UNPOOLED" in logs[0]["set_one_of"]


def test_the_migrations_have_one_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from coolhunter_api.entrypoints import migrate

    config = Config()
    config.set_main_option("script_location", str(migrate.MIGRATIONS))
    assert ScriptDirectory.from_config(config).get_heads() == ["0003"]


def test_the_first_migration_creates_the_store_tables():
    from coolhunter_api.entrypoints import migrate
    from coolhunter_api.infrastructure.pg_stores import metadata

    source = (migrate.MIGRATIONS / "versions" / "0001_shopper_tables.py").read_text()
    for table in metadata.tables.values():
        assert f'"{table.name}"' in source
        for column in table.columns:
            assert f'"{column.name}"' in source
    for index in {i for t in metadata.tables.values() for i in t.indexes}:
        assert f'"{index.name}"' in source


def test_the_matcher_migration_creates_the_matcher_tables():
    from coolhunter_api.entrypoints import migrate
    from coolhunter_api.infrastructure.pg_matcher_stores import metadata

    source = (
        migrate.MIGRATIONS / "versions" / "0003_matcher_quota_and_conversations.py"
    ).read_text()
    for table in metadata.tables.values():
        assert f'"{table.name}"' in source
        for column in table.columns:
            assert f'"{column.name}"' in source
    for index in {i for t in metadata.tables.values() for i in t.indexes}:
        assert f'"{index.name}"' in source
