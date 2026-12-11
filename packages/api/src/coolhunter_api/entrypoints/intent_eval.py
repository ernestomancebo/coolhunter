"""The intent suite's labelled replies, and how one is asked (`entrypoints.evals` runs it).

Every row of evals/intent_phrasings.jsonl is a reply to one of the shopper's
questions at one site: a choose row offers intents and is labelled with the one
the reply expresses, a confirm row offers none and is labelled yes (True), no
(False) or unsure (None). `ask` sends a row to the IntentClassifier the way its
call site does. The adapter logs a `decision_answered` event (latency, cost) for
each answer and a `decision_model_failed` event (error type, HTTP status) for each
failed call; `cause` words the failures for a report.
"""

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.facts import CURRENCY_ANSWER
from coolhunter_api.application.ports import IntentClassifier

PHRASINGS = Path(__file__).resolve().parents[3] / "evals" / "intent_phrasings.jsonl"
# the instructions a confirm site asks with, as its call site does; others ask for a yes
INSTRUCTIONS = {"currency": CURRENCY_ANSWER}

Label = str | bool | None


class Ask(BaseModel):
    """A reply to one question: choose asks have intents, confirm asks have none."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    site: str
    question: str
    intents: dict[str, str]
    reply: str


class Row(Ask):
    """An Ask labelled with what the reply means."""

    expected: Label


class Answer(BaseModel):
    """What the classifier read; a failed call reads nothing and is never right."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    got: Label = None
    failed: bool = False

    def is_right(self, expected: Label) -> bool:
        return not self.failed and self.got == expected


def load_rows(path: Path = PHRASINGS) -> list[Row]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Row.model_validate(json.loads(line)) for line in lines if line.strip()]


async def ask(row: Ask, classifier: IntentClassifier) -> Label:
    """Ask the classifier about one reply. Raises what the classifier raises."""
    if row.intents:
        return await classifier.choose(row.question, row.reply, row.intents)
    return await classifier.confirm(
        row.question, row.reply, instructions=INSTRUCTIONS.get(row.site)
    )


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def number(value: Any) -> float:
    try:
        return float(value)
    except TypeError, ValueError:
        return 0.0


def cause(event: Mapping[str, Any]) -> str:
    """A `decision_model_failed` event in words: its error type, and HTTP status if any."""
    kind, status = str(event.get("error_type")), event.get("status")
    return kind if status is None else f"{kind} status {status}"
