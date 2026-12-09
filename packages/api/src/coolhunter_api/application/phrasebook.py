"""Varied wording for the shopper's fixed lines, picked from reviewed phrasings.

A fixed line (a module constant such as ASK_TAN) is both its canonical wording
and its key. Its phrasings are written offline, by
`python -m coolhunter_api.entrypoints.phrasings`, reviewed, and checked in as
phrasings.json next to this module. Nothing is generated at runtime, so a
reworded line can never drop a promise nobody read.

Each line names the words every phrasing must keep (`Phrase.must_say`): the
answer options a parser reads ("tan", "burn", "both", "not sure") and the
promises the shopper makes ("delete"). The generator drops a phrasing that
loses one, and the tests check the checked-in file. Editing a line's canonical
wording orphans its phrasings until they are generated again; until then the
line is said as written.
"""

import json
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files

PHRASINGS_FILE = "phrasings.json"

Pick = Callable[[Sequence[str]], str]


@dataclass(frozen=True, slots=True)
class Phrase:
    """A fixed line, and the words any other wording of it must keep."""

    text: str
    must_say: tuple[str, ...] = ()

    def missing(self, wording: str) -> tuple[str, ...]:
        """The required words `wording` lacks, ignoring case."""
        lowered = wording.lower()
        return tuple(word for word in self.must_say if word.lower() not in lowered)


class Phrasebook:
    """Says a fixed line in one of its wordings: as written, or a phrasing."""

    def __init__(
        self,
        phrasings: Mapping[str, Sequence[str]] | None = None,
        pick: Pick = random.choice,
    ) -> None:
        self._phrasings = {line: tuple(p) for line, p in (phrasings or {}).items()}
        self._pick = pick

    def say(self, line: str) -> str:
        """`line` itself or one of its phrasings; `line` when it has none."""
        return self._pick((line, *self._phrasings.get(line, ())))

    def phrasings(self, line: str) -> tuple[str, ...]:
        return self._phrasings.get(line, ())

    @classmethod
    def load(cls, pick: Pick = random.choice) -> Phrasebook:
        """The checked-in phrasings; every line as written when the file is absent."""
        resource = files(__package__).joinpath(PHRASINGS_FILE)
        if not resource.is_file():
            return cls(pick=pick)
        return cls(json.loads(resource.read_text(encoding="utf-8")), pick=pick)


# Every line as written: the default where no phrasings are wired in (tests).
AS_WRITTEN = Phrasebook()
