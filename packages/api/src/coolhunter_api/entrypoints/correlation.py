"""Ties one request's records together across services with X-Correlation-Id.

The web app sends the id with each request it forwards. A well-formed id goes on
the request span (correlation.id), into every structlog record of the request
(correlation_id), and back in the response header. A missing, empty or malformed
one is ignored: the request runs as it would without this middleware, in a trace
of its own. The id is an opaque token, never user data.
"""

import re

import structlog
from opentelemetry import trace
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADER = "x-correlation-id"

_WELL_FORMED = re.compile(r"[A-Za-z0-9._-]{1,128}")


def _from(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == HEADER.encode("latin-1"):
            sent = value.decode("latin-1")
            return sent if _WELL_FORMED.fullmatch(sent) else None
    return None


class CorrelationScope:
    """Makes the request's correlation id current while the request runs."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        correlation_id = _from(scope)
        if correlation_id is None:
            await self._app(scope, receive, send)
            return
        # the request span the FastAPI instrumentation opened, when there is one
        trace.get_current_span().set_attribute("correlation.id", correlation_id)

        async def echo(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[HEADER] = correlation_id
            await send(message)

        with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
            await self._app(scope, receive, echo)
