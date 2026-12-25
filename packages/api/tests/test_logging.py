import asyncio
import io
import json
import logging
from datetime import UTC

import httpx
import pytest
import structlog
from coolhunter_api.infrastructure.serpapi import SerpApiSearch
from coolhunter_api.platform.clock import SystemClock
from coolhunter_api.platform.logging import MAX_STRING_LENGTH, configure_logging
from pydantic import SecretStr

SENTINEL = "SENTINEL-user-text-9f2c"


def test_keeps_allowlisted_fields_and_drops_the_rest():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info(
        "decision_answered",
        component="garment",
        correlation_id="req-123",
        latency_ms=12.5,
        crop=b"pixels",
        description="red shirt",
        serpapi_key="k",
        garment_id="g-42",
    )
    text = stream.getvalue()
    record = json.loads(text)
    assert record["event"] == "decision_answered"
    assert record["level"] == "info"
    assert record["component"] == "garment"
    assert record["correlation_id"] == "req-123"
    assert record["latency_ms"] == 12.5
    for key in ("crop", "description", "serpapi_key", "garment_id"):
        assert key not in record
    for value in ("pixels", "red shirt", "g-42"):
        assert value not in text


def test_user_key_survives_the_key_suffix_rule():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("decision_answered", user_key="hmac-abc123")
    assert json.loads(stream.getvalue())["user_key"] == "hmac-abc123"


def test_string_values_only_for_the_named_fields():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info(
        "decision_answered",
        model="gemma",
        outcome="answered",
        status="SENTINEL-status",
        cases="3",
    )
    record = json.loads(stream.getvalue())
    assert record["model"] == "gemma"
    assert record["outcome"] == "answered"
    assert "status" not in record
    assert "cases" not in record


def test_string_values_are_length_capped():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("decision_answered", component="c" * 500)
    assert len(json.loads(stream.getvalue())["component"]) == MAX_STRING_LENGTH


def test_numbers_and_booleans_are_kept():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info(
        "decision_answered",
        cost=0.02,
        elapsed=1.5,
        cases=3,
        kept=True,
        removed=0,
        lines=7,
        status=200,
    )
    record = json.loads(stream.getvalue())
    assert record["cost"] == 0.02
    assert record["elapsed"] == 1.5
    assert record["cases"] == 3
    assert record["kept"] is True
    assert record["removed"] == 0
    assert record["lines"] == 7
    assert record["status"] == 200


def test_the_search_page_event_keeps_its_telemetry_after_redaction():
    # search_page reports how many, how long and how it ended; a field off the allowlist would vanish
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("search_page", outcome="page", count=3, latency_ms=41)
    record = json.loads(stream.getvalue())
    assert record["outcome"] == "page"
    assert record["count"] == 3
    assert record["latency_ms"] == 41
    assert "duration_ms" not in record


def test_nested_bytes_and_secrets_never_leak():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info(
        "decision_answered",
        model={"text": SENTINEL},
        operation=[SENTINEL],
        cost={"usd": 1.0, "text": SENTINEL},
        dataset=SENTINEL.encode(),
        outcome=SecretStr(SENTINEL),
        other=SecretStr(SENTINEL),
        profile={"name": SENTINEL},
    )
    text = stream.getvalue()
    record = json.loads(text)
    for key in ("model", "operation", "cost", "dataset", "outcome", "other", "profile"):
        assert key not in record
    assert SENTINEL not in text


def test_secret_values_are_never_written():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("decision_answered", other=SecretStr("hunter2"))
    assert "hunter2" not in stream.getvalue()
    assert "other" not in json.loads(stream.getvalue())


def test_exception_message_never_leaves_the_process():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    try:
        raise ValueError(SENTINEL)
    except ValueError:
        structlog.get_logger().exception("shopper_turn_failed", component="turn")
    text = stream.getvalue()
    record = json.loads(text)
    assert record["error_type"] == "ValueError"
    assert record["component"] == "turn"
    for key in ("exc_info", "exception", "stack_info"):
        assert key not in record
    assert SENTINEL not in text
    assert "Traceback" not in text


def test_exception_instance_sets_error_type_and_is_not_written():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    failure = KeyError(SENTINEL)
    structlog.get_logger().error("redis_failed", exc_info=failure)
    text = stream.getvalue()
    assert json.loads(text)["error_type"] == "KeyError"
    assert SENTINEL not in text


def test_stack_info_is_dropped():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("decision_answered", stack_info=SENTINEL)
    text = stream.getvalue()
    assert "stack_info" not in json.loads(text)
    assert SENTINEL not in text


def test_system_clock_is_utc():
    assert SystemClock().now().tzinfo is UTC


@pytest.fixture
def restore_http_loggers():
    names = ("httpx", "httpcore")
    levels = {name: logging.getLogger(name).level for name in names}
    yield
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


def test_http_libraries_never_log_the_search_url_or_key(caplog, restore_http_loggers):
    key, query = "sk-secret-key-123", "very private denim jacket"
    configure_logging("INFO", io.StringIO())

    async def go():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
        async with httpx.AsyncClient(transport=transport) as client:
            search = SerpApiSearch(SecretStr(key), client, timeout=5.0)
            await search.search(query, "us", "en")

    with caplog.at_level(logging.INFO):
        asyncio.run(go())

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert key not in text
    assert "api_key" not in text
    assert query not in text
    assert "jacket" not in text


def test_http_loggers_are_set_to_warning(restore_http_loggers):
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    configure_logging("DEBUG", io.StringIO())
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).level == logging.WARNING
