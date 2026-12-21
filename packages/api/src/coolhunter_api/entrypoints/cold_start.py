"""Time each cold start and send it to Logfire as one event.

The image's CMD writes the wall-clock time to COOLHUNTER_BOOT_EPOCH before Python
starts. This module adds when the imports finished and when the lifespan did, and on
the first request that is not the health check it emits "cold start" once with the
differences in milliseconds:

    cold_start.boot_to_imported_ms    Python start and every import
    cold_start.imported_to_ready_ms   the lifespan (the database pool opens here)
    cold_start.boot_to_ready_ms       the two together: what the process itself costs
    cold_start.arrival_to_boot_ms     the platform: scheduling and pulling the image,
                                      from the request's arrival to the CMD's first line
    cold_start.arrival_to_ready_ms    what the first caller waited, before any handler ran

The arrival is the millisecond timestamp inside Vercel's request id (x-vercel-id), so
the last two need that header; without it they are left out. The event holds no
user data and no path. Nothing is emitted when COOLHUNTER_BOOT_EPOCH is not set (a
run outside the image), and a failed emit never reaches the request.
"""

import re
import time
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

import logfire
import structlog
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

BOOT_EPOCH = "COOLHUNTER_BOOT_EPOCH"
HEALTH_PATH = "/healthz"
_log = structlog.get_logger()
# x-vercel-id: "pdx1::gtgjw-1797804147040-7157a4809975": the middle part is epoch ms
_ARRIVAL = re.compile(r"-(\d{13})-")


def boot_epoch(environ: Mapping[str, str]) -> float | None:
    """Seconds since the epoch at which the CMD began, or None if it did not say."""
    try:
        return float(environ[BOOT_EPOCH])
    except KeyError, ValueError:
        return None


def request_arrival(vercel_id: str | None) -> float | None:
    """Seconds since the epoch at which Vercel received the request, from its id."""
    match = _ARRIVAL.search(vercel_id or "")
    return int(match.group(1)) / 1000 if match else None


def cold_start_attributes(
    *, boot: float, imported: float, ready: float | None, arrival: float | None
) -> dict[str, float]:
    """The event's numbers, in ms. A negative arrival_to_boot_ms means clock skew."""

    def ms(start: float, end: float) -> float:
        return round((end - start) * 1000, 1)

    found = {"cold_start.boot_to_imported_ms": ms(boot, imported)}
    if ready is not None:
        found["cold_start.imported_to_ready_ms"] = ms(imported, ready)
        found["cold_start.boot_to_ready_ms"] = ms(boot, ready)
    if arrival is not None:
        found["cold_start.arrival_to_boot_ms"] = ms(arrival, boot)
        if ready is not None:
            found["cold_start.arrival_to_ready_ms"] = ms(arrival, ready)
    return found


class _ColdStart:
    def __init__(
        self,
        boot: float,
        imported: float,
        emit: Callable[..., object],
    ) -> None:
        self.boot = boot
        self.imported = imported
        self.ready: float | None = None
        self._emit = emit
        self._sent = False

    def first_request(self, scope: Scope) -> None:
        if self._sent:
            return
        self._sent = True
        headers = {name.lower(): value for name, value in scope["headers"]}
        raw = headers.get(b"x-vercel-id")
        vercel_id = raw.decode("latin-1") if raw is not None else None
        attributes: dict[str, Any] = cold_start_attributes(
            boot=self.boot,
            imported=self.imported,
            ready=self.ready,
            arrival=request_arrival(vercel_id),
        )
        if vercel_id is not None:
            attributes["vercel.request_id"] = vercel_id
        try:
            self._emit("cold start", **attributes)
        except Exception as error:  # noqa: BLE001 - telemetry never fails a request
            _log.warning("cold_start_emit_failed", error_type=type(error).__name__)


class _FirstRequest:
    """Reports the cold start on the first request that is not the health check."""

    def __init__(self, app: ASGIApp, cold_start: _ColdStart) -> None:
        self._app = app
        self._cold_start = cold_start

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") != HEALTH_PATH:
            self._cold_start.first_request(scope)
        await self._app(scope, receive, send)


def instrument_cold_start(
    app: FastAPI,
    environ: Mapping[str, str],
    clock: Callable[[], float] = time.time,
    emit: Callable[..., object] = logfire.info,
) -> None:
    """Call once the app's modules are imported; `clock` is read now and again when
    the lifespan has finished."""
    boot = boot_epoch(environ)
    if boot is None:
        return
    cold_start = _ColdStart(boot, clock(), emit)
    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        async with inner(application) as state:
            cold_start.ready = clock()
            yield state

    app.router.lifespan_context = lifespan
    app.add_middleware(_FirstRequest, cold_start=cold_start)
