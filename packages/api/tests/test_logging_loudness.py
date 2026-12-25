"""Export failures are loud on stderr, rate-limited, and never change the app's behaviour."""

import io
import json
import logging

import logfire
import pytest
import structlog
from coolhunter_api.platform import logging as bridge
from coolhunter_api.platform.logging import (
    ExportFailureHandler,
    LogfireForwarder,
    configure_logging,
)
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

SECRET = "SENTINEL-url-and-payload-7c3d"
OTEL = "opentelemetry.sdk.trace.export"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    clock = Clock()
    monkeypatch.setattr(bridge, "_now", clock)
    yield clock
    bridge._attach_export_failure_handler(False)
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()


def _stderr_lines(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().err.splitlines()]


class Broken:
    def __init__(self, **kwargs) -> None:
        pass

    def __call__(self, logger, name, event_dict):
        raise ConnectionError(SECRET)


def test_a_failing_forward_is_loud_on_stderr_and_the_local_record_survives(
    monkeypatch, capsys
):
    monkeypatch.setattr(logfire, "StructlogProcessor", Broken)
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)

    structlog.get_logger().info("decision_answered", component="turn", latency_ms=2.0)

    assert _stderr_lines(capsys) == [
        {
            "event": "logfire_forward_failed",
            "level": "error",
            "error_type": "ConnectionError",
        }
    ]
    [local] = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert local["event"] == "decision_answered"
    assert local["latency_ms"] == 2.0
    assert SECRET not in stream.getvalue()


def test_forward_failures_are_rate_limited_and_count_the_suppressed(
    monkeypatch, capsys, fresh
):
    forwarder = LogfireForwarder(Broken())
    event = {"event": "decision_answered", "level": "info"}

    forwarder(None, "info", dict(event))  # t=0: written at once
    fresh.now += 0.5
    forwarder(None, "info", dict(event))  # suppressed
    fresh.now += 30
    forwarder(None, "info", dict(event))  # suppressed
    lines = _stderr_lines(capsys)
    assert len(lines) == 1

    fresh.now += 31  # past the 60 s interval since the last line
    forwarder(None, "info", dict(event))
    lines += _stderr_lines(capsys)
    assert lines == [
        {
            "event": "logfire_forward_failed",
            "level": "error",
            "error_type": "ConnectionError",
        },
        {
            "event": "logfire_forward_failed",
            "level": "error",
            "error_type": "ConnectionError",
            "removed": 2,
        },
    ]


def test_a_failing_forward_never_raises_into_the_caller(monkeypatch):
    event = {"event": "decision_answered", "level": "info"}
    assert LogfireForwarder(Broken())(None, "info", event) is event


def test_export_failure_records_become_one_stderr_line_without_message(capsys):
    configure_logging("INFO", io.StringIO(), export=True)
    try:
        raise ConnectionError(SECRET)
    except ConnectionError:
        logging.getLogger(OTEL).exception(f"Exception while exporting {SECRET}.")

    lines = _stderr_lines(capsys)
    assert lines == [
        {
            "event": "logfire_export_failed",
            "level": "error",
            "error_type": "ConnectionError",
        }
    ]
    assert SECRET not in json.dumps(lines)


def test_an_export_error_without_an_exception_omits_the_error_type(capsys):
    configure_logging("INFO", io.StringIO(), export=True)
    logging.getLogger(OTEL).error("export failed %s", SECRET)

    assert _stderr_lines(capsys) == [
        {"event": "logfire_export_failed", "level": "error"}
    ]


def test_export_warnings_and_info_stay_off_stderr(capsys):
    configure_logging("INFO", io.StringIO(), export=True)
    logging.getLogger(OTEL).warning("retrying %s", SECRET)
    logging.getLogger(OTEL).info("exported")

    assert capsys.readouterr().err == ""


def test_export_failure_lines_are_rate_limited(capsys, fresh):
    configure_logging("INFO", io.StringIO(), export=True)
    log = logging.getLogger(OTEL)
    for _ in range(5):
        log.error("failed")

    lines = _stderr_lines(capsys)
    assert lines == [{"event": "logfire_export_failed", "level": "error"}]


def test_repeated_configure_keeps_exactly_one_export_handler():
    stream = io.StringIO()
    for _ in range(3):
        configure_logging("INFO", stream, export=True)
    handlers = [
        h
        for h in logging.getLogger("opentelemetry").handlers
        if isinstance(h, ExportFailureHandler)
    ]
    assert len(handlers) == 1


def test_configure_without_export_detaches_the_export_handler():
    configure_logging("INFO", io.StringIO(), export=True)
    configure_logging("INFO", io.StringIO())
    assert not [
        h
        for h in logging.getLogger("opentelemetry").handlers
        if isinstance(h, ExportFailureHandler)
    ]


def test_a_broken_logfire_setup_runs_on_locally_and_says_so(monkeypatch, capsys):
    def no_logfire(**kwargs):
        raise RuntimeError("bad credentials")

    monkeypatch.setattr(logfire, "StructlogProcessor", no_logfire)
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)
    structlog.get_logger().info("decision_answered", component="turn")

    assert _stderr_lines(capsys) == [
        {
            "event": "logfire_export_failed",
            "level": "error",
            "error_type": "RuntimeError",
        }
    ]
    assert json.loads(stream.getvalue())["event"] == "decision_answered"


def test_a_request_succeeds_while_the_export_fails(monkeypatch, capsys):
    monkeypatch.setattr(logfire, "StructlogProcessor", Broken)
    stream = io.StringIO()
    configure_logging("INFO", stream, export=True)

    async def ping(request):
        structlog.get_logger().info("decision_answered", component="turn")
        return JSONResponse({"ok": True})

    client = TestClient(Starlette(routes=[Route("/ping", ping)]))
    response = client.get("/ping")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert json.loads(stream.getvalue())["event"] == "decision_answered"
    assert _stderr_lines(capsys)[0]["event"] == "logfire_forward_failed"
