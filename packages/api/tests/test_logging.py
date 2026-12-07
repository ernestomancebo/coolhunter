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
from coolhunter_api.platform.logging import configure_logging
from pydantic import SecretStr


def test_redacts_sensitive_values():
    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info(
        "event",
        crop=b"pixels",
        description="red shirt",
        serpapi_key="k",
        garment_id="0",
        blob=b"\x00",
    )
    text = stream.getvalue()
    record = json.loads(text)
    assert record["garment_id"] == "0"
    assert record["blob"] == "<bytes>"
    for key in ("crop", "description", "serpapi_key"):
        assert key not in record
    for value in ("pixels", "red shirt"):
        assert value not in text


def test_secret_str_is_masked():
    from pydantic import SecretStr

    stream = io.StringIO()
    configure_logging("INFO", stream)
    structlog.get_logger().info("event", other=SecretStr("hunter2"))
    assert json.loads(stream.getvalue())["other"] == "**********"
    assert "hunter2" not in stream.getvalue()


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
