"""Structured JSON logging that never emits photos, crops, descriptions or secrets."""

import logging
import sys
from typing import TextIO

import structlog
from pydantic import SecretStr

SENSITIVE_KEYS = {
    "photo",
    "image",
    "crop",
    "thumbnail",
    "description",
    "query",
    "content",
}
_SENSITIVE_SUFFIXES = ("_key", "_secret", "token")


def redact(logger, method_name, event_dict):
    cleaned = {}
    for key, value in event_dict.items():
        if key in SENSITIVE_KEYS or key.endswith(_SENSITIVE_SUFFIXES):
            continue
        if isinstance(value, bytes | bytearray):
            value = "<bytes>"
        elif isinstance(value, SecretStr):
            value = "**********"
        cleaned[key] = value
    return cleaned


def configure_logging(level: str, stream: TextIO = sys.stdout) -> None:
    # httpx and httpcore log full request URLs at INFO; the SerpAPI URL carries the
    # api_key and the description as `q`. Safe to call again.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            structlog.stdlib.NAME_TO_LEVEL[level.lower()]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=stream),
        cache_logger_on_first_use=False,
    )
