"""The structlog-to-Logfire bridge, against Logfire's in-memory capture (nothing is sent).

Logfire 6 exports each log record as a span whose `logfire.span_type` is "log"; the
message template is the event name and `logfire.level_num` is the severity.
"""

import asyncio
import io
import json

import logfire
import pytest
import structlog
from coolhunter_api.entrypoints.correlation import HEADER, CorrelationScope
from coolhunter_api.platform.logging import (
    LogfireForwarder,
    configure_logging,
    has_logfire_write_credential,
    should_export_logs,
)
from coolhunter_api.platform.settings import Settings
from logfire.testing import capfire  # noqa: F401  (the fixture)
from opentelemetry import trace
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

SENTINEL = "SENTINEL-user-text-4b1e"
TOKEN = "pylf_v1_test_token"
ENV_NAMES = (
    "COOLHUNTER_LOGFIRE_TOKEN",
    "LOGFIRE_TOKEN",
    "COOLHUNTER_LOGFIRE_EXPORT_LOGS",
    "LOGFIRE_CREDENTIALS_DIR",
)
# Logfire's numeric severities for the levels structlog emits
LEVEL_NUMBERS = {"debug": 5, "info": 9, "warning": 13, "error": 17, "critical": 21}
_LOG_SPAN = "logfire.span_type"


@pytest.fixture(autouse=True)
def fresh_structlog(monkeypatch, tmp_path):
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    yield
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()


def _forwarders() -> list[object]:
    return [
        p
        for p in structlog.get_config()["processors"]
        if isinstance(p, LogfireForwarder)
    ]


def _logs(exporter) -> list[dict]:
    """The exported log records, in order (each is a span of span_type "log")."""
    spans = exporter.exported_spans_as_dict()
    return [s for s in spans if s["attributes"].get(_LOG_SPAN) == "log"]


def test_one_log_per_event_with_equal_severity(capfire):  # noqa: F811
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    log = structlog.get_logger()
    log.info("decision_answered", component="turn", latency_ms=3.0)
    log.warning("catalog_failed", component="catalog", error_type="TimeoutError")

    local = [json.loads(line) for line in stream.getvalue().splitlines()]
    exported = _logs(capfire.exporter)
    assert len(local) == len(exported) == 2
    assert [r["attributes"]["logfire.msg_template"] for r in exported] == [
        "decision_answered",
        "catalog_failed",
    ]
    for record, log_record in zip(local, exported, strict=True):
        level_num = log_record["attributes"]["logfire.level_num"]
        assert level_num == LEVEL_NUMBERS[record["level"]]


def test_log_inside_a_span_shares_its_trace_and_parent(capfire):  # noqa: F811
    configure_logging("INFO", io.StringIO(), export=True)
    with logfire.span("request"):
        current = trace.get_current_span().get_span_context()
        structlog.get_logger().info("decision_answered", component="turn")
    [record] = _logs(capfire.exporter)
    assert record["context"]["trace_id"] == current.trace_id
    assert record["parent"]["span_id"] == current.span_id


def test_sentinels_never_reach_the_exporter(capfire):  # noqa: F811
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    nested = {"text": SENTINEL, "profile": {"name": SENTINEL}}
    log = structlog.get_logger()
    log.info(
        "decision_answered",
        component="turn",
        model=nested,
        operation=[SENTINEL],
        dataset=SENTINEL.encode(),
        user_text=SENTINEL,
        profile=nested,
        credentials=SecretStr(SENTINEL),
    )
    try:
        raise ValueError(SENTINEL)
    except ValueError:
        log.exception("shopper_turn_failed", component="turn")

    exported = json.dumps(capfire.exporter.exported_spans_as_dict(), default=str)
    assert SENTINEL not in exported
    assert SENTINEL not in stream.getvalue()
    [failure] = [
        r
        for r in _logs(capfire.exporter)
        if r["attributes"]["logfire.msg_template"] == "shopper_turn_failed"
    ]
    assert failure["attributes"]["error_type"] == "ValueError"


def test_exported_attributes_equal_the_local_record(capfire):  # noqa: F811
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    structlog.get_logger().info(
        "decision_answered",
        component="turn",
        correlation_id="corr-1",
        user_key="uk-1",
        latency_ms=3.5,
        cost=0.01,
        kept=True,
        model="m1",
        profile={"name": SENTINEL},
    )
    [local] = [json.loads(line) for line in stream.getvalue().splitlines()]
    [record] = _logs(capfire.exporter)
    attributes = {
        k: v
        for k, v in record["attributes"].items()
        if not k.startswith(("logfire.", "code."))
    }
    expected = {
        k: v for k, v in local.items() if k not in ("event", "level", "timestamp")
    }
    assert attributes == expected
    assert record["attributes"]["logfire.msg_template"] == local["event"]


def test_correlation_id_and_user_key_survive_the_scrubber(capfire):  # noqa: F811
    configure_logging("INFO", io.StringIO(), export=True)
    structlog.contextvars.bind_contextvars(correlation_id="corr-123")
    structlog.get_logger().info(
        "decision_answered", user_key="a" * 64, component="turn"
    )
    [record] = _logs(capfire.exporter)
    assert record["attributes"]["correlation_id"] == "corr-123"
    assert record["attributes"]["user_key"] == "a" * 64


def test_repeated_configure_adds_exactly_one_forwarder(capfire):  # noqa: F811
    stream = io.StringIO()
    for _ in range(3):
        configure_logging("INFO", stream, export=True)
    assert len(_forwarders()) == 1
    structlog.get_logger().info("decision_answered", component="turn")
    assert len(stream.getvalue().splitlines()) == 1
    assert len(_logs(capfire.exporter)) == 1


def test_configure_without_export_removes_the_forwarder(capfire):  # noqa: F811
    configure_logging("INFO", io.StringIO(), export=True)
    configure_logging("INFO", io.StringIO())
    assert _forwarders() == []


def test_a_requests_correlation_id_reaches_the_local_and_the_logfire_record(
    capfire,  # noqa: F811
):
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)

    async def ping(request):
        structlog.get_logger().info("decision_answered", component="turn")
        return JSONResponse({"ok": True})

    app = Starlette(routes=[Route("/ping", ping)])
    app.add_middleware(CorrelationScope)
    response = TestClient(app).get("/ping", headers={HEADER: "web-req-42"})

    assert response.status_code == 200
    [local] = [json.loads(line) for line in stream.getvalue().splitlines()]
    [record] = _logs(capfire.exporter)
    assert local["correlation_id"] == "web-req-42"
    assert record["attributes"]["correlation_id"] == "web-req-42"
    assert "correlation_id" not in structlog.contextvars.get_contextvars()


def test_forwarder_swallows_its_own_failures():
    def boom(logger, name, event_dict):
        raise RuntimeError("exporter down")

    event = {"event": "decision_answered", "level": "info"}
    assert LogfireForwarder(boom)(None, "info", event) is event


def test_failing_forwarder_keeps_local_output(monkeypatch):
    class Broken:
        def __init__(self, **kwargs):
            pass

        def __call__(self, logger, name, event_dict):
            raise RuntimeError("exporter down")

    monkeypatch.setattr(logfire, "StructlogProcessor", Broken)
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    structlog.get_logger().info("decision_answered", component="turn", latency_ms=2.0)
    [record] = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert record["event"] == "decision_answered"
    assert record["latency_ms"] == 2.0


def test_debug_records_follow_the_level_before_forwarding(capfire):  # noqa: F811
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    structlog.get_logger().debug("decision_answered", component="turn")
    assert stream.getvalue() == ""
    assert _logs(capfire.exporter) == []


@pytest.mark.parametrize(
    ("token", "flag", "expected"),
    [
        (TOKEN, True, True),
        (TOKEN, False, False),
        (None, True, False),
        (None, False, False),
    ],
)
def test_export_needs_both_a_token_and_the_flag(token, flag, expected):
    settings = Settings(
        logfire_token=SecretStr(token) if token else None,
        logfire_export_logs=flag,
    )
    assert should_export_logs(settings) is expected


def test_a_credentials_file_counts_as_a_write_credential(tmp_path):
    data = tmp_path / ".logfire"
    data.mkdir()
    (data / "logfire_credentials.json").write_text("{}")
    settings = Settings(logfire_export_logs=True)
    assert has_logfire_write_credential(settings) is True
    assert should_export_logs(settings) is True


def test_an_empty_token_is_no_credential():
    settings = Settings(logfire_token=SecretStr(""), logfire_export_logs=True)
    assert has_logfire_write_credential(settings) is False


def test_export_settings_read_the_environment(monkeypatch):
    monkeypatch.setenv("COOLHUNTER_LOGFIRE_EXPORT_LOGS", "true")
    monkeypatch.setenv("LOGFIRE_TOKEN", TOKEN)
    settings = Settings()
    assert settings.logfire_export_logs is True
    assert should_export_logs(settings) is True


def test_export_is_off_by_default(monkeypatch):
    monkeypatch.setenv("LOGFIRE_TOKEN", TOKEN)
    assert Settings().logfire_export_logs is False
    assert should_export_logs(Settings()) is False


@pytest.mark.parametrize(
    ("export_logs", "token", "flag", "expected"),
    [
        (False, TOKEN, True, False),  # the tests' app: local only
        (True, TOKEN, True, True),  # the real app with flag and credential
        (True, None, True, False),  # the real app without a credential
        (True, TOKEN, False, False),  # the real app with the flag off
    ],
)
def test_the_shopper_lifespan_exports_only_on_the_real_path(
    monkeypatch, export_logs, token, flag, expected
):
    from types import SimpleNamespace

    from coolhunter_api.entrypoints import shopper_api

    calls: list[bool] = []

    def record(level, stream=None, *, export=False):
        calls.append(export)

    monkeypatch.setattr(shopper_api, "configure_logging", record)
    monkeypatch.setattr(shopper_api, "check_shopper_settings", lambda settings: None)
    monkeypatch.setattr(shopper_api, "_build", lambda own: object())
    settings = Settings(
        logfire_token=SecretStr(token) if token else None,
        logfire_export_logs=flag,
    )
    container = SimpleNamespace(
        platform=SimpleNamespace(settings=lambda: settings),
        adapters=SimpleNamespace(closers=list, agent_memory=lambda: None),
    )

    async def start():
        app = shopper_api.create_shopper_app(container, export_logs=export_logs)
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(start())
    assert calls == [expected]
