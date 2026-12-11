"""What one shopper turn spent on AI Gateway, summed across its model calls.

`run_turn` opens a count; the Gateway adapters add the cost each response reports
(chat completions in usage.cost, decisions in provider_metadata.gateway.cost).
The count lives in a context variable, so the tasks LangGraph starts for the
graph's nodes add to the same total. Outside a count, adding does nothing.
"""

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import LLMResult

_spent: ContextVar[list[float] | None] = ContextVar(
    "coolhunter_turn_cost", default=None
)


@contextmanager
def counting() -> Iterator[Callable[[], float]]:
    """Count the costs added inside the block; yields a function giving the total."""
    bucket: list[float] = []
    token = _spent.set(bucket)
    try:
        yield lambda: sum(bucket)
    finally:
        _spent.reset(token)


def add(cost: Any) -> None:
    """Add one response's cost to the turn being counted; non-numbers are ignored."""
    bucket = _spent.get()
    if bucket is None:
        return
    try:
        value = float(cost)
    except TypeError, ValueError:
        return
    if math.isfinite(value):
        bucket.append(value)


class GatewayCostCallback(AsyncCallbackHandler):
    """Adds the cost the Gateway reports with each chat completion."""

    async def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        usage = (response.llm_output or {}).get("token_usage") or {}
        add(usage.get("cost"))
