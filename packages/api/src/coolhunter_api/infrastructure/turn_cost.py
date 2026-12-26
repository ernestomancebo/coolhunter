"""What one shopper turn spent on AI Gateway, summed across its model calls.

`run_turn` opens a count; the Gateway adapters add the cost each response reports
(chat completions in usage.cost, decisions in provider_metadata.gateway.cost).
The count lives in a context variable, so the tasks LangGraph starts for the
graph's nodes add to the same total. Counts nest: a cost also adds to every
count around the one it lands in, so an eval case that runs several turns gets
their sum. Outside a count, adding does nothing.

The same callback notes which chat model answered each call (`noting_models`),
so a turn's trace shows when the fallback model answered instead of the first.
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
# the open notes of answering models, outermost first
_answered: ContextVar[tuple[list[str], ...]] = ContextVar(
    "coolhunter_turn_models", default=()
)


@contextmanager
def listing() -> Iterator[list[float]]:
    """Collect the costs added inside the block, one for each response that reported
    one: an empty list is "nobody said", which a total of 0 is not."""
    bucket: list[float] = []
    token = _spent.set((*_spent.get(), bucket))
    try:
        yield bucket
    finally:
        _spent.reset(token)


@contextmanager
def counting() -> Iterator[Callable[[], float]]:
    """Count the costs added inside the block; yields a function giving the total."""
    with listing() as bucket:
        yield lambda: sum(bucket)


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


@contextmanager
def noting_models() -> Iterator[Callable[[], tuple[str, ...]]]:
    """Note the chat models that answer inside the block; yields a function giving
    each one once, in the order they first answered."""
    names: list[str] = []
    token = _answered.set((*_answered.get(), names))
    try:
        yield lambda: tuple(dict.fromkeys(names))
    finally:
        _answered.reset(token)


def note_model(name: Any) -> None:
    """Note the model that answered one call; anything but a non-empty string is ignored."""
    if isinstance(name, str) and name:
        for names in _answered.get():
            names.append(name)


class GatewayCostCallback(AsyncCallbackHandler):
    """Adds the cost the Gateway reports with each chat completion, and notes the
    model that answered it (the fallback's name when the fallback answered)."""

    async def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        output = response.llm_output or {}
        usage = output.get("token_usage") or {}
        add(usage.get("cost"))
        note_model(output.get("model_name"))
