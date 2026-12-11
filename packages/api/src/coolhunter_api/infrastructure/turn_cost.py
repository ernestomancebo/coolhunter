"""What one shopper turn spent on AI Gateway, summed across its model calls.

`run_turn` opens a count; the Gateway adapters add the cost each response reports
(chat completions in usage.cost, decisions in provider_metadata.gateway.cost).
The count lives in a context variable, so the tasks LangGraph starts for the
graph's nodes add to the same total. Counts nest: a cost also adds to every
count around the one it lands in, so an eval case that runs several turns gets
their sum. Outside a count, adding does nothing.
"""

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import LLMResult

# the open counts, outermost first
_spent: ContextVar[tuple[list[float], ...]] = ContextVar(
    "coolhunter_turn_cost", default=()
)


@contextmanager
def counting() -> Iterator[Callable[[], float]]:
    """Count the costs added inside the block; yields a function giving the total."""
    bucket: list[float] = []
    token = _spent.set((*_spent.get(), bucket))
    try:
        yield lambda: sum(bucket)
    finally:
        _spent.reset(token)


def amount(cost: Any) -> float | None:
    """A cost the Gateway reported (a number or a decimal string) as a float, or None."""
    try:
        value = float(cost)
    except TypeError, ValueError:
        return None
    return value if math.isfinite(value) else None


def add(cost: Any) -> None:
    """Add one response's cost to the turn being counted; non-numbers are ignored."""
    value = amount(cost)
    if value is not None:
        for bucket in _spent.get():
            bucket.append(value)


class GatewayCostCallback(AsyncCallbackHandler):
    """Adds the cost the Gateway reports with each chat completion."""

    async def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        usage = (response.llm_output or {}).get("token_usage") or {}
        add(usage.get("cost"))
