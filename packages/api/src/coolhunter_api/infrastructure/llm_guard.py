"""Guardrails shared by the adapters that call a chat model.

A deadline that turns every failure into one empty error, a short retry on transient
transport errors, scrubbing of links and money from model text, one JSON-object
parse that tolerates a ``` fence, and the person's text quoted as JSON data.
Nothing here logs: a prompt may carry profile data.
"""

import asyncio
import json
from collections.abc import Awaitable, Sequence
from typing import Any

from langchain_core.messages import BaseMessage
from langchain_core.runnables import Runnable
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from coolhunter_api.infrastructure.describer import is_transient
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.platform.text import drop_amounts, drop_urls

ATTEMPTS = 2
ELLIPSIS = "…"


async def within[T, E: UpstreamError](
    timeout: float, error: type[E], work: Awaitable[T]
) -> T:
    """`work` under a deadline; any failure, the timeout included, is an empty `error`."""
    try:
        async with asyncio.timeout(timeout):
            return await work
    except Exception as failure:  # noqa: BLE001 - every failure is the same empty error
        raise to_upstream(failure, error) from None


async def invoke_retrying(
    runnable: Runnable[Any, Any],
    messages: Sequence[BaseMessage],
    attempts: int = ATTEMPTS,
) -> Any:
    """runnable.ainvoke(messages), tried again on a transient transport error only."""
    retrying = AsyncRetrying(
        retry=retry_if_exception(is_transient),
        stop=stop_after_attempt(attempts),
        wait=wait_exponential_jitter(multiplier=0.25, max=2),
        reraise=True,
    )
    return await retrying(runnable.ainvoke, messages)


def scrub(text: str) -> str:
    """Model text without money amounts or anything link-like."""
    return drop_urls(drop_amounts(text))


def clip(text: str, max_chars: int) -> str:
    """The text cut to max_chars, ending with an ellipsis when cut."""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - len(ELLIPSIS)].rstrip() + ELLIPSIS


def as_data(text: str) -> str:
    """The person's text as a JSON string, links dropped: data for the model, not rules."""
    return json.dumps(drop_urls(text), ensure_ascii=False)


def delimited(text: str, tag: str) -> str:
    """The person's text as data between <tag> and </tag>, never able to close the tag.

    The text is a JSON string (see as_data) whose < and > are escaped, so neither a
    closing tag nor a new one can appear inside it.
    """
    quoted = as_data(text).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<{tag}>{quoted}</{tag}>"


def unfence(text: str) -> str:
    """The text without a surrounding ``` fence. No regex: no backtracking."""
    text = text.strip()
    if text.startswith("```"):
        newline = text.find("\n")
        text = text[newline + 1 :] if newline >= 0 else text[3:]
    return text.removesuffix("```").strip()


def content_text(content: Any) -> str:
    """A message's content as plain text, whether a string or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part
            if isinstance(part, str)
            else str(part.get("text", ""))
            if isinstance(part, dict)
            else ""
            for part in content
        )
    return ""


def json_object(raw: str) -> dict[str, Any] | None:
    """The JSON object in the text (fenced or with words around it), or None."""
    text = unfence(raw)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
