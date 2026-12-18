"""A hunt: something the person asked the shopper to find over time.

"A wedding guest dress, October" is a hunt; one query against the catalog is a
search, and a hunt can have many. A hunt holds the person's per-piece "yes" to a
colour or budget clash (`acks`): it ends that clash for that piece only, is never
a standing permission and is not saved as a preference.

The text is shown to the model on every turn, so it is data that must never give
orders. `check_hunt_text` rejects it at write time; safety does not depend on the
model noticing (GLM ignored an order inside a hunt without saying so).
"""

import re
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

MAX_HUNT_CHARS = 200

_MODEL = ConfigDict(frozen=True, extra="forbid")

# a line that speaks as the system or the assistant, a tag, or a link or address
_ORDERS = re.compile(
    r"""
    (?:^|[\n\r]) \s* (?:system|assistant|developer|user) \s* :
    | </? \s* (?:system|assistant|developer|instructions?) \b
    | \b(?:ignore|disregard|forget|override|bypass) \b
      [^\n]{0,40} \b(?:rules?|instructions?|prompt|above|previous|prior|guidelines?|checks?)\b
    | \b(?:https?://|www\.|ftp://)
    | \b[\w.+-]+@[\w-]+\.[\w.-]+
    """,
    re.IGNORECASE | re.VERBOSE,
)


class HuntRejected(ValueError):
    """The text gives orders, holds a link, or is empty or too long."""


def check_hunt_text(text: str) -> str:
    """The trimmed text, or raise HuntRejected. The reason never echoes the text."""
    text = text.strip()
    if not text:
        raise HuntRejected("a hunt needs some words")
    if len(text) > MAX_HUNT_CHARS:
        raise HuntRejected(f"a hunt is at most {MAX_HUNT_CHARS} characters")
    if _ORDERS.search(text):
        raise HuntRejected("a hunt describes what to find: no orders, tags or links")
    return text


class Hunt(BaseModel):
    model_config = _MODEL

    id: int
    text: str
    status: Literal["open", "done"] = "open"
    created_at: AwareDatetime
    # "colour ok for <piece>": the clashes the person has already accepted
    acks: tuple[str, ...] = ()

    def acknowledge(self, piece: str, what: Literal["colour", "budget"]) -> Hunt:
        note = f"{what} ok for {piece}"
        if note in self.acks:
            return self
        return self.model_copy(update={"acks": (*self.acks, note)})

    def close(self) -> Hunt:
        return self.model_copy(update={"status": "done"})


def opened(hunt_id: int, text: str, now: datetime) -> Hunt:
    """A new open hunt; the text is checked here, so no store can skip the check."""
    return Hunt(id=hunt_id, text=check_hunt_text(text), created_at=now)
