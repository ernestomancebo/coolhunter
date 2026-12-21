"""Flush the Logfire exporter at shutdown: at most once, within a timeout, never raising.

The SDK buffers logs and spans, so a process that exits can drop its last batch. Three
paths flush the buffer, all through one ExportFlush so it runs once:

- normal exit (atexit);
- SIGTERM, from install_sigterm_flush. Uvicorn's own SIGTERM handler only asks the
  server to stop (its `capture_signals` puts the previous handler back when the
  graceful shutdown has finished and then re-raises the signal). So by the time our
  handler runs, requests have drained and the ASGI lifespan has ended; the handler
  flushes, then chains to the previous handler, or re-raises the default so the
  process still ends by SIGTERM. Nothing here delays Uvicorn's shutdown.
- the migration's `finally` (migrate.py), which calls the flusher directly.

SIGKILL cannot be handled, and the last batch is lost then; that is accepted.
"""

import atexit
import os
import signal
import threading
from collections.abc import Callable
from contextlib import suppress
from types import FrameType
from typing import Any

import logfire

DEFAULT_TIMEOUT_S = 5.0


def flush_logfire(timeout_s: float) -> None:
    """Flush the SDK's buffered exporter, waiting at most `timeout_s` seconds."""
    logfire.force_flush(timeout_millis=max(1, int(timeout_s * 1000)))


def run_bounded(call: Callable[[], Any], timeout_s: float) -> bool:
    """Run `call` on a daemon thread and wait at most `timeout_s`; True if it finished.

    A call that hangs keeps running in its daemon thread and cannot hold the process.
    Never raises.
    """
    done = threading.Event()

    def run() -> None:
        try:
            with suppress(Exception):
                call()
        finally:
            done.set()

    try:
        threading.Thread(target=run, name="logfire-flush", daemon=True).start()
    except RuntimeError:  # no thread could be started
        return False
    return done.wait(timeout_s)


def _terminate(signum: int) -> None:
    """Die by the signal: the default disposition, then the signal to ourselves."""
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


class ExportFlush:
    """A flush that runs at most once, bounded by `timeout_s`. Never raises."""

    def __init__(
        self,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        *,
        flush: Callable[[float], Any] = flush_logfire,
    ) -> None:
        self._timeout_s = timeout_s
        self._flush = flush
        self._lock = threading.Lock()
        self._ran = False

    def __call__(self) -> None:
        with self._lock:
            if self._ran:
                return
            self._ran = True
        with suppress(Exception):
            run_bounded(lambda: self._flush(self._timeout_s), self._timeout_s)


def install_sigterm_flush(
    timeout_s: float = DEFAULT_TIMEOUT_S,
    *,
    enabled: bool,
    flush: Callable[[float], Any] = flush_logfire,
    reraise: Callable[[int], None] = _terminate,
) -> ExportFlush:
    """Flush on normal exit and on SIGTERM. Does nothing when `enabled` is False.

    Returns the flusher, which is also registered with atexit. The SIGTERM handler
    chains to the handler that was installed before it: a Python callable is called
    first and decides the outcome; the default disposition is re-raised.
    """
    flusher = ExportFlush(timeout_s, flush=flush)
    if not enabled:
        return flusher
    previous = signal.getsignal(signal.SIGTERM)

    def on_sigterm(signum: int, frame: FrameType | None) -> None:
        try:
            if callable(previous):
                previous(signum, frame)
        finally:
            flusher()
        if callable(previous) or previous == signal.SIG_IGN:
            return
        reraise(signum)

    atexit.register(flusher)
    with suppress(ValueError):  # signal handlers can only be set on the main thread
        signal.signal(signal.SIGTERM, on_sigterm)
    return flusher
