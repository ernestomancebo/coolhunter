"""How long a process's first use of something slow takes, sent once per name.

A cold container pays for things a warm one does not: Clerk's key set is fetched on the
first token and the database connects on the first query. `record` sends one Logfire
event per name ("first use", with first_use.name and first_use.ms), so a cold start's
first request can be split into its parts. Nothing is sent until `enable` is called
(shopper_main does), so tests and the other entrypoints stay silent, and a failing
sink never reaches the caller. The event holds a fixed name and a duration: no URL,
no token, no query.
"""

import contextlib
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_lock = threading.Lock()
_seen: set[str] = set()
_sink: Callable[..., object] | None = None


def enable(sink: Callable[..., object] | None = None) -> None:
    """Start sending; `sink` defaults to logfire.info."""
    global _sink
    if sink is None:
        import logfire

        sink = logfire.info
    _sink = sink


def disable() -> None:
    """Stop sending and forget which names were sent (for tests)."""
    global _sink
    _sink = None
    with _lock:
        _seen.clear()


def record(name: str, seconds: float) -> None:
    sink = _sink
    if sink is None:
        return
    with _lock:
        if name in _seen:
            return
        _seen.add(name)
    # telemetry never fails the work it times
    with contextlib.suppress(Exception):
        sink(
            "first use",
            **{"first_use.name": name, "first_use.ms": round(seconds * 1000, 1)},
        )


@contextmanager
def timed(name: str) -> Iterator[None]:
    """Record how long the block takes, if it is the first one under `name`."""
    start = time.perf_counter()
    try:
        yield
    finally:
        record(name, time.perf_counter() - start)
