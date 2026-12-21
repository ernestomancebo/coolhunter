"""The garment characteristics a ranking or an exclusion names: a category and a
normalized value, matched against the style quiz's vocabulary.

A value that is a quiz option's label or slug becomes that option's slug, so
"Silk and satin" and the quiz's materials.silk-satin are the same characteristic.
Anything else stays free text. Nothing here reads the clock.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from coolhunter_api.domain.style_quiz import QUIZ

_MODEL = ConfigDict(frozen=True, extra="forbid")

ClothingCategory = Literal["colour", "material", "silhouette", "aesthetic"]

MAX_VALUE_LENGTH = 120


# (call) the style quiz question each category's known vocabulary comes from
_QUIZ_QUESTION = {
    "colour": "colours",
    "material": "materials",
    "silhouette": "silhouette",
    "aesthetic": "aesthetics",
}


def _vocabulary() -> dict[tuple[str, str], str]:
    """(category, casefolded label or slug) -> the quiz option's slug, the part of
    its id after the question ("materials.silk-satin" -> "silk-satin")."""
    known: dict[tuple[str, str], str] = {}
    for category, question_id in _QUIZ_QUESTION.items():
        for option in next(q for q in QUIZ.questions if q.id == question_id).options:
            slug = option.id.split(".", 1)[1]
            known[(category, slug)] = slug
            known[(category, option.label.casefold())] = slug
    return known


_KNOWN = _vocabulary()


def normalize_value(category: str, value: str) -> str:
    """Trim and collapse whitespace, then casefold; a quiz label or slug for the
    category becomes the quiz option's slug."""
    folded = " ".join(value.split()).casefold()
    return _KNOWN.get((category, folded), folded)


def _identity(category: str, value: str) -> tuple[str, str]:
    return category, normalize_value(category, value).casefold()


class ClothingKey(BaseModel):
    """What identifies a characteristic: its category and normalized value."""

    model_config = _MODEL

    category: ClothingCategory
    value: Annotated[str, StringConstraints(max_length=MAX_VALUE_LENGTH)]

    @field_validator("value")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        if not " ".join(value.split()):
            raise ValueError("value must not be empty")
        return value

    @property
    def identity(self) -> tuple[str, str]:
        return _identity(self.category, self.value)
