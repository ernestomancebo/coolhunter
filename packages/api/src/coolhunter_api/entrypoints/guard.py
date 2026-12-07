"""Outermost pure-ASGI guard: bound the request body and swallow every escaping error.

Starlette parses a whole multipart body (spooling to disk past 1 MiB) before a handler
runs, so the size limit is enforced here: a declared Content-Length over the limit is
refused before any byte is read, and streamed bytes are counted so a chunked or lying
body is cut off once over the limit. Anything that escapes the inner app becomes a bare
500; only the exception type is logged, never its text (it may hold descriptions or URLs).
"""

from collections.abc import Callable, Mapping

import structlog
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Room for multipart framing (boundaries, part headers) around the photo itself.
FRAMING_SLACK = 64 * 1024
_PROBLEM = "application/problem+json"
_log = structlog.get_logger()


def problem(
    slug: str, title: str, status: int, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = {"type": slug, "title": title, "status": status, "detail": ""}
    return JSONResponse(body, status_code=status, media_type=_PROBLEM, headers=headers)


class _TooLarge(Exception):
    pass


class BodyGuard:
    def __init__(self, app: ASGIApp, max_body: Callable[[Scope], int]) -> None:
        self._app = app
        self._max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False
        seen = 0

        async def tracked(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            limit = self._max_body(scope) + FRAMING_SLACK
            declared = dict(scope["headers"]).get(b"content-length")
            if declared is not None and declared.isdigit() and int(declared) > limit:
                await problem("photo-too-large", "Photo too large", 413)(
                    scope, receive, send
                )
                return

            async def counted() -> Message:
                nonlocal seen
                message = await receive()
                if message["type"] == "http.request":
                    seen += len(message.get("body", b""))
                    if seen > limit:
                        raise _TooLarge
                return message

            await self._app(scope, counted, tracked)
        except _TooLarge:
            if not started:
                await problem("photo-too-large", "Photo too large", 413)(
                    scope, receive, send
                )
        except Exception as error:  # noqa: BLE001 - never re-raised: uvicorn would log the text
            _log.error("unhandled_error", error_type=type(error).__name__)
            if not started:
                await problem("internal-error", "Internal error", 500)(
                    scope, receive, send
                )


class TunnelGuard:
    """Tunnelled requests (they carry a Cloudflare header) may reach only /keiki/turn."""

    def __init__(self, app: ASGIApp, allowed_path: str = "/keiki/turn") -> None:
        self._app = app
        self._allowed = allowed_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] != self._allowed:
            names = {name for name, _ in scope["headers"]}
            if b"cf-ray" in names or b"cf-connecting-ip" in names:
                await problem("not-found", "Not found", 404)(scope, receive, send)
                return
        await self._app(scope, receive, send)
