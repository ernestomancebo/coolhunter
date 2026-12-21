import pytest
import structlog
from coolhunter_api.entrypoints.correlation import HEADER, CorrelationScope
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

_exporter = InMemorySpanExporter()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(_exporter))
_tracer = _provider.get_tracer("test")


@pytest.fixture
def spans():
    _exporter.clear()
    return _exporter


def _client() -> tuple[TestClient, list[str | None]]:
    seen: list[str | None] = []

    # Starlette, not FastAPI: once Logfire is configured (see test_logging_export) its
    # FastAPI instrumentation wraps the app and the span this test reads is its own.
    async def ping(request):
        seen.append(structlog.contextvars.get_contextvars().get("correlation_id"))
        return JSONResponse({"ok": "yes"})

    app = Starlette(routes=[Route("/ping", ping)])
    app.add_middleware(CorrelationScope)

    async def traced(scope, receive, send):
        # stands in for the request span Logfire's FastAPI instrumentation opens
        with _tracer.start_as_current_span("GET /ping"):
            await app(scope, receive, send)

    return TestClient(traced), seen


def test_the_callers_correlation_id_is_kept_logged_and_echoed(spans):
    client, seen = _client()

    response = client.get("/ping", headers={HEADER: "web-3f2a.91_b"})

    assert response.headers[HEADER] == "web-3f2a.91_b"
    assert seen == ["web-3f2a.91_b"]
    (span,) = spans.get_finished_spans()
    assert span.attributes["correlation.id"] == "web-3f2a.91_b"


@pytest.mark.parametrize(
    "sent", [None, "", "has space", "a" * 129, "new\nline", "<script>"]
)
def test_without_a_usable_id_the_request_runs_as_before(spans, sent):
    client, seen = _client()
    headers = {} if sent is None else {HEADER: sent}

    response = client.get("/ping", headers=headers)

    assert response.status_code == 200
    assert HEADER not in response.headers
    assert seen == [None]
    (span,) = spans.get_finished_spans()
    assert "correlation.id" not in span.attributes


def test_the_id_is_unbound_after_the_request(spans):
    client, _ = _client()
    client.get("/ping", headers={HEADER: "one"})

    assert "correlation_id" not in structlog.contextvars.get_contextvars()
