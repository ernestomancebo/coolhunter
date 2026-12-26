"""The migrate entrypoint: Alembic upgrade head under a Postgres advisory lock."""

import json
from unittest.mock import MagicMock

import pytest
import structlog.testing
from logfire.testing import capfire  # noqa: F401  (the fixture)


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
    assert "set_one_of" not in logs[0]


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


def test_the_third_migration_creates_the_closet_tables():
    from coolhunter_api.entrypoints import migrate
    from coolhunter_api.infrastructure.closet_store import metadata

    source = (migrate.MIGRATIONS / "versions" / "0003_closet_tables.py").read_text()
    for table in metadata.tables.values():
        assert f'"{table.name}"' in source
        for column in table.columns:
            assert f'"{column.name}"' in source
    for index in {i for t in metadata.tables.values() for i in t.indexes}:
        assert f'"{index.name}"' in source


SENTINEL = "SENTINEL-user-text-9d2f"
MIGRATE_ENV = (
    "COOLHUNTER_LOGFIRE_TOKEN",
    "COOLHUNTER_LOGFIRE_EXPORT_LOGS",
    "LOGFIRE_CREDENTIALS_DIR",
)


@pytest.fixture
def migrate_run(clean_env, monkeypatch, tmp_path):
    """migrate.main with the database and Logfire's configuration replaced."""
    from coolhunter_api.entrypoints import migrate, telemetry

    monkeypatch.chdir(tmp_path)
    for name in MIGRATE_ENV:
        clean_env.delenv(name, raising=False)
    clean_env.setenv(
        "COOLHUNTER_DATABASE_URL_UNPOOLED", "postgresql://u:p@direct.example/db"
    )
    state = {"configured": [], "flushes": [], "upgrade": None}
    state["real_configure"] = telemetry.configure_logfire

    def upgrade(url, script_location):
        if state["upgrade"] is not None:
            raise state["upgrade"]

    monkeypatch.setattr(migrate, "upgrade", upgrade)
    monkeypatch.setattr(
        telemetry,
        "configure_logfire",
        lambda settings, environ: state["configured"].append(settings),
    )
    monkeypatch.setattr(
        migrate,
        "flush_logfire",
        lambda timeout_s: state["flushes"].append(timeout_s),
    )
    yield clean_env, state, migrate
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


def _exported(exporter):
    spans = exporter.exported_spans_as_dict()
    return [s for s in spans if s["attributes"].get("logfire.span_type") == "log"]


def test_the_container_path_exports_one_sanitized_log_with_component_migration(
    migrate_run,
    capfire,  # noqa: F811
    capsys,
):
    env, state, migrate = migrate_run
    env.setenv("COOLHUNTER_BOOT_EPOCH", "1797804152.25")
    env.setenv("COOLHUNTER_LOGFIRE_TOKEN", "pylf_v1_test_token")
    env.setenv("COOLHUNTER_LOGFIRE_EXPORT_LOGS", "true")

    assert migrate.main() == 0

    assert len(state["configured"]) == 1
    [record] = _exported(capfire.exporter)
    attributes = record["attributes"]
    assert attributes["logfire.msg_template"] == "database_schema_up_to_date"
    assert attributes["component"] == "migration"
    # the SDK's own logfire.* and code.* keys aside, the record is the allowlisted event
    ours = {
        k: v for k, v in attributes.items() if not k.startswith(("logfire.", "code."))
    }
    assert ours == {"component": "migration"}
    [local] = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert local["component"] == "migration"
    assert state["flushes"] == [5.0]


def test_standalone_run_stays_local_and_exports_nothing(
    migrate_run,
    capfire,  # noqa: F811
    capsys,
):
    env, state, migrate = migrate_run
    env.setenv("COOLHUNTER_LOGFIRE_TOKEN", "pylf_v1_test_token")
    env.setenv("COOLHUNTER_LOGFIRE_EXPORT_LOGS", "true")

    assert migrate.main() == 0

    assert state["configured"] == []
    assert _exported(capfire.exporter) == []
    [local] = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert local["event"] == "database_schema_up_to_date"
    assert "component" not in local
    assert state["flushes"] == []


def test_absent_credentials_still_run_locally(migrate_run, capsys):
    env, state, migrate = migrate_run
    from coolhunter_api.entrypoints import telemetry

    # the real Logfire configuration runs; with no token and no .logfire/ file
    # nothing is sent, and the export switch is off
    env.setattr(telemetry, "configure_logfire", state["real_configure"])
    env.setenv("COOLHUNTER_BOOT_EPOCH", "1797804152.25")
    env.setenv("COOLHUNTER_LOGFIRE_EXPORT_LOGS", "true")

    assert migrate.main() == 0

    [local] = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert local["event"] == "database_schema_up_to_date"
    assert local["component"] == "migration"


def test_a_failure_emits_the_exception_class_only_and_keeps_the_exit(
    migrate_run,
    capfire,  # noqa: F811
    capsys,
):
    env, state, migrate = migrate_run
    env.setenv("COOLHUNTER_BOOT_EPOCH", "1797804152.25")
    env.setenv("COOLHUNTER_LOGFIRE_TOKEN", "pylf_v1_test_token")
    env.setenv("COOLHUNTER_LOGFIRE_EXPORT_LOGS", "true")
    state["upgrade"] = RuntimeError(SENTINEL)

    with pytest.raises(RuntimeError):
        migrate.main()

    [record] = _exported(capfire.exporter)
    assert record["attributes"]["logfire.msg_template"] == "migration_failed"
    assert record["attributes"]["error_type"] == "RuntimeError"
    assert record["attributes"]["component"] == "migration"
    assert SENTINEL not in json.dumps(capfire.exporter.exported_spans_as_dict())
    assert SENTINEL not in capsys.readouterr().err
    assert state["flushes"] == [5.0]
