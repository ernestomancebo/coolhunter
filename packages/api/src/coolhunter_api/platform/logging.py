"""Structured JSON logging. An event keeps only the fields on an allowlist.

Every event passes one redaction step, which is an allowlist: a field leaves the
process only if it is on ALLOWED_FIELDS (or is the event name, level or timestamp).
Strings are kept for the named string fields only and capped in length; numbers and
booleans are kept; nested maps and sequences, bytes and secrets are dropped. An
exception is reduced to its class name (error_type): its message and traceback never
reach a sink. The same sanitised record goes to the console JSON stream and, when
export is on, to Logfire through LogfireForwarder.
"""

import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, MutableMapping
from contextlib import suppress
from pathlib import Path
from typing import Any, TextIO

import structlog

from coolhunter_api.platform.settings import Settings

# The only fields an event may carry. Adding one is a reviewed change to this set.
ALLOWED_FIELDS = frozenset(
    {
        "correlation_id",
        "user_key",
        "component",
        "model",
        "outcome",
        "error_type",
        "status",
        "operation",
        "latency_ms",
        "elapsed",
        "cost",
        "dataset",
        "cases",
        "count",
        "kept",
        "lines",
        "removed",
    }
)
# Structlog's own keys: always kept, as strings.
_STRUCTURAL_FIELDS = frozenset({"event", "level", "timestamp"})
# The only allowlisted fields whose values may be strings.
STRING_FIELDS = frozenset(
    {
        "correlation_id",
        "user_key",
        "component",
        "model",
        "outcome",
        "error_type",
        "operation",
        "dataset",
    }
)
MAX_STRING_LENGTH = 120
# Exception payloads: replaced by error_type before any sink sees the event.
_EXCEPTION_KEYS = frozenset({"exc_info", "exception", "stack_info"})

_CREDENTIALS_DIR_ENV = "LOGFIRE_CREDENTIALS_DIR"
_CREDENTIALS_DIR_DEFAULT = ".logfire"
_CREDENTIALS_FILE = "logfire_credentials.json"


def _exception_of(info: Any) -> BaseException | None:
    if info is True:
        return sys.exc_info()[1]
    if isinstance(info, BaseException):
        return info
    if isinstance(info, tuple) and len(info) == 3:
        return info[1]
    return None


def _kept_value(key: str, value: Any) -> tuple[bool, Any]:
    if isinstance(value, bool | int | float):
        return True, value
    if isinstance(value, str) and (key in STRING_FIELDS or key in _STRUCTURAL_FIELDS):
        return True, value[:MAX_STRING_LENGTH]
    return False, None


def redact(
    logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
) -> dict[str, Any]:
    """Keep the allowlisted fields and nothing else; reduce an exception to its class."""
    exc = _exception_of(event_dict.get("exc_info"))
    cleaned: dict[str, Any] = {}
    for key, value in event_dict.items():
        if key in _EXCEPTION_KEYS or key not in ALLOWED_FIELDS | _STRUCTURAL_FIELDS:
            continue
        keep, kept = _kept_value(key, value)
        if keep:
            cleaned[key] = kept
    if exc is not None:
        cleaned["error_type"] = type(exc).__name__
    return cleaned


_ALARM_INTERVAL_SECONDS = 60.0
_OTEL_LOGGER = "opentelemetry"


def _now() -> float:
    return time.monotonic()


class FailureAlarm:
    """One JSON line on stderr per export failure, at most once per interval.

    The first failure is written at once. Failures inside the interval are counted and
    reported as `removed` on the next line written. Nothing here raises: a broken stderr
    must not break the app either.
    """

    def __init__(self, event: str) -> None:
        self._event = event
        self._lock = threading.Lock()
        self._last: float | None = None
        self._suppressed = 0

    def report(self, error_type: str | None) -> None:
        with self._lock:
            now = _now()
            if self._last is not None and now - self._last < _ALARM_INTERVAL_SECONDS:
                self._suppressed += 1
                return
            line: dict[str, Any] = {"event": self._event, "level": "error"}
            if error_type is not None:
                line["error_type"] = error_type
            if self._suppressed:
                line["removed"] = self._suppressed
            self._suppressed = 0
            self._last = now
        with suppress(Exception):
            sys.stderr.write(json.dumps(line) + "\n")
            sys.stderr.flush()


class LogfireForwarder:
    """Hands each sanitised event to Logfire's structlog processor, never failing.

    The event is returned unchanged, so the JSON renderer after it still writes the
    local record even if the export raised. A failure is loud on stderr (rate-limited).
    """

    def __init__(
        self, forward: Callable[..., Any], alarm: FailureAlarm | None = None
    ) -> None:
        self._forward = forward
        self._alarm = alarm or FailureAlarm("logfire_forward_failed")

    def __call__(
        self, logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        try:
            self._forward(logger, method_name, dict(event_dict))
        except Exception as error:  # noqa: BLE001 - the local record must survive
            with suppress(Exception):
                self._alarm.report(type(error).__name__)
        return event_dict


class ExportFailureHandler(logging.Handler):
    """Turns ERROR records of the OpenTelemetry loggers into one stderr JSON line each.

    The record's message is never written: exporter messages can carry payloads or URLs.
    Only the exception class is reported, when the record has one.
    """

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self._alarm = FailureAlarm("logfire_export_failed")

    def emit(self, record: logging.LogRecord) -> None:
        with suppress(Exception):
            error_type = None
            info = record.exc_info
            if info and info[0] is not None:
                error_type = info[0].__name__
            self._alarm.report(error_type)


def _attach_export_failure_handler(enabled: bool) -> None:
    """Exactly one handler on the OpenTelemetry logger while export is on, none otherwise."""
    logger = logging.getLogger(_OTEL_LOGGER)
    existing = [h for h in logger.handlers if isinstance(h, ExportFailureHandler)]
    if not enabled:
        for handler in existing:
            logger.removeHandler(handler)
        return
    if not existing:
        logger.addHandler(ExportFailureHandler())
    for handler in existing[1:]:
        logger.removeHandler(handler)


def has_logfire_write_credential(settings: Settings) -> bool:
    """A write token (COOLHUNTER_LOGFIRE_TOKEN, else LOGFIRE_TOKEN) or the .logfire/ file.

    The file is the credentials file `logfire init` writes, in LOGFIRE_CREDENTIALS_DIR
    when that is set, else in .logfire/ under the working directory.
    """
    token = settings.logfire_token
    if token is not None and token.get_secret_value().strip():
        return True
    directory = Path(os.environ.get(_CREDENTIALS_DIR_ENV, _CREDENTIALS_DIR_DEFAULT))
    return (directory / _CREDENTIALS_FILE).is_file()


def should_export_logs(settings: Settings) -> bool:
    """Export is on only when the flag is set and a write credential is present."""
    return settings.logfire_export_logs and has_logfire_write_credential(settings)


def configure_logging(
    level: str, stream: TextIO = sys.stdout, *, export: bool = False
) -> None:
    # httpx and httpcore log full request URLs at INFO; the SerpAPI URL carries the
    # api_key and the description as `q`. Safe to call again.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact,
    ]
    _attach_export_failure_handler(export)
    if export:
        try:
            import logfire

            processors.append(
                LogfireForwarder(logfire.StructlogProcessor(console_log=False))
            )
        except Exception as error:  # noqa: BLE001 - run on, locally, and say so
            with suppress(Exception):
                FailureAlarm("logfire_export_failed").report(type(error).__name__)
    processors.append(structlog.processors.JSONRenderer())
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            structlog.stdlib.NAME_TO_LEVEL[level.lower()]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=stream),
        cache_logger_on_first_use=False,
    )
