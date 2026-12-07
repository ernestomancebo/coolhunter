import re
import unicodedata

from pydantic import BaseModel, ConfigDict, field_validator

MAX_DESCRIPTION_CHARS = 200


class Description(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str

    @field_validator("text")
    @classmethod
    def _within_bounds(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("description must not be empty")
        if len(value) > MAX_DESCRIPTION_CHARS:
            raise ValueError(f"description exceeds {MAX_DESCRIPTION_CHARS} characters")
        return value


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_trailing(char: str) -> bool:
    return char.isspace() or unicodedata.category(char).startswith("P")


def shorten(text: str, limit: int) -> str:
    result = _collapse(text)
    if len(result) > limit:
        cut = result.rfind(" ", 0, limit)
        result = result[:cut] if cut > 0 else result[:limit]
    end = len(result)
    while end > 0 and _is_trailing(result[end - 1]):
        end -= 1
    return result[:end]


def normalise(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).lower()
    spaced = "".join(
        " " if unicodedata.category(c).startswith("P") else c for c in folded
    )
    return _collapse(spaced)
