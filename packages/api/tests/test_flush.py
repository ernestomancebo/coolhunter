"""The bounded Logfire flush at shutdown, with a fake flush (nothing is sent)."""

import signal
import threading
import time

import pytest
from coolhunter_api.platform import flush as flush_module
from coolhunter_api.platform.flush import ExportFlush, install_sigterm_flush


@pytest.fixture(autouse=True)
def restore_handlers(monkeypatch):
    """Put SIGTERM back and keep atexit from registering anything for real."""
    original = signal.getsignal(signal.SIGTERM)
    registered: list = []
    monkeypatch.setattr(flush_module.atexit, "register", registered.append)
    yield registered
    signal.signal(signal.SIGTERM, original)


@pytest.fixture
def release():
    """A hung flush waits on this event; setting it lets the daemon thread finish."""
    event = threading.Event()
    yield event
    event.set()


def _recorder(calls: list):
    def flush(timeout_s):
        calls.append(("flush", timeout_s))

    return flush


def test_the_flush_runs_once_with_the_timeout():
    calls: list = []
    flusher = ExportFlush(2.5, flush=_recorder(calls))

    flusher()
    flusher()
    flusher()

    assert calls == [("flush", 2.5)]


def test_a_hung_flush_returns_at_the_timeout(release):
    flusher = ExportFlush(0.2, flush=lambda timeout_s: release.wait())

    started = time.monotonic()
    flusher()

    assert time.monotonic() - started < 2.0


def test_a_failing_flush_never_raises():
    def boom(timeout_s):
        raise RuntimeError("exporter down")

    ExportFlush(1.0, flush=boom)()  # must not raise


def test_sigterm_chains_the_previous_handler_then_flushes():
    calls: list = []

    def previous(signum, frame):
        calls.append(("previous", signum))

    signal.signal(signal.SIGTERM, previous)

    install_sigterm_flush(3.0, enabled=True, flush=_recorder(calls), reraise=None)
    handler = signal.getsignal(signal.SIGTERM)
    handler(signal.SIGTERM, None)

    assert calls == [("previous", signal.SIGTERM), ("flush", 3.0)]


def test_sigterm_with_the_default_handler_reraises_the_signal():
    calls: list = []
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    install_sigterm_flush(
        3.0,
        enabled=True,
        flush=_recorder(calls),
        reraise=lambda signum: calls.append(("reraise", signum)),
    )

    signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    assert calls == [("flush", 3.0), ("reraise", signal.SIGTERM)]


def test_a_hung_flush_does_not_block_the_sigterm_handler(release):
    signal.signal(signal.SIGTERM, lambda signum, frame: None)
    install_sigterm_flush(
        0.2,
        enabled=True,
        flush=lambda timeout_s: release.wait(),
        reraise=None,
    )

    started = time.monotonic()
    signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    assert time.monotonic() - started < 2.0


def test_the_flush_also_runs_at_normal_exit(restore_handlers):
    calls: list = []
    install_sigterm_flush(4.0, enabled=True, flush=_recorder(calls), reraise=None)

    [at_exit] = restore_handlers
    at_exit()
    at_exit()

    assert calls == [("flush", 4.0)]


def test_export_disabled_installs_nothing(restore_handlers):
    calls: list = []
    before = signal.getsignal(signal.SIGTERM)

    install_sigterm_flush(4.0, enabled=False, flush=_recorder(calls), reraise=None)

    assert signal.getsignal(signal.SIGTERM) is before
    assert restore_handlers == []
    assert calls == []
