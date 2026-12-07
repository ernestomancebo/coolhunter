"""POST /keiki/turn: authenticate, parse and hand off. No business logic lives here.

Nothing of the payload, the token or the signature is echoed in a response or logged:
every failure is a fixed problem body.
"""

import asyncio
import json
import time

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from coolhunter_api.entrypoints.guard import problem
from coolhunter_api.entrypoints.keiki_signature import verify_signature
from coolhunter_api.entrypoints.keiki_turn import KeikiTurn

_log = structlog.get_logger()

MAX_BODY = 256 * 1024
_UNAUTHORIZED = ("unauthorized", "Unauthorized", 401)


def _rejected(reason: str) -> None:
    _log.info("keiki_turn", outcome="rejected", reason=reason)


async def _read_capped(request: Request) -> bytes | None:
    """The raw body, or None once it is over the cap (never buffers past the cap)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _schedule(app: FastAPI, turn: KeikiTurn, token: str) -> None:
    processor = app.state.keiki_processor
    tasks: set[asyncio.Task[None]] = app.state.keiki_tasks
    task = asyncio.create_task(processor.process(turn, token))
    tasks.add(task)
    task.add_done_callback(tasks.discard)


def register_keiki_route(app: FastAPI) -> None:
    @app.post("/keiki/turn", include_in_schema=False)
    async def keiki_turn(request: Request) -> JSONResponse:
        body = await _read_capped(request)
        if body is None:
            _rejected("too-large")
            return problem("payload-too-large", "Payload too large", 413)
        secret = request.app.state.keiki_secret
        if not verify_signature(
            request.headers.get("keiki-signature"), body, secret, time.time()
        ):
            _rejected("signature")
            return problem(*_UNAUTHORIZED)
        try:
            payload = json.loads(body)
        except Exception:  # noqa: BLE001 - never echo the payload
            _rejected("json")
            return problem("invalid-request", "Invalid request", 422)
        try:
            turn = KeikiTurn.model_validate(payload)
        except Exception:  # noqa: BLE001 - never echo the payload
            _rejected("shape")
            return problem("invalid-request", "Invalid request", 422)
        token = request.headers.get("keiki-turn-token")
        if not token:
            _rejected("token")
            return problem(*_UNAUTHORIZED)
        try:
            if await request.app.state.keiki_processor.accept(turn, token):
                _schedule(request.app, turn, token)
        except Exception:  # noqa: BLE001 - the slug is the only trace
            _log.warning("keiki_accept_failed")
        return JSONResponse({}, status_code=202)
