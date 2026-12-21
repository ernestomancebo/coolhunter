"""Clothing preferences the user states directly: a shopping department and
colour, material, silhouette, aesthetic and brand choices.

Unlike the style quiz result, these are plain facts the user confirmed one by one,
so each carries its own confirmation stamp. A choice is identified by its category
and normalized value; one polarity per characteristic. Nothing here reads the
clock: callers pass `now`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    field_validator,
    model_validator,
)

from coolhunter_api.domain.style_quiz import QUIZ

_MODEL = ConfigDict(frozen=True, extra="forbid")

ShoppingDepartment = Literal["mens", "womens", "any", "unisex"]
ClothingCategory = Literal["colour", "material", "silhouette", "aesthetic", "brand"]
ClothingPolarity = Literal["like", "avoid", "exclude"]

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
    """Trim and collapse whitespace, then casefold; brand names keep their case.

    A value that is a quiz option's label or slug for its category becomes that
    option's slug, so "Silk and satin" stated in chat and the quiz's
    materials.silk-satin are the same fact. Anything else stays free text.
    """
    collapsed = " ".join(value.split())
    if category == "brand":
        return collapsed
    folded = collapsed.casefold()
    return _KNOWN.get((category, folded), folded)


def _identity(category: str, value: str) -> tuple[str, str]:
    return category, normalize_value(category, value).casefold()


class ClothingKey(BaseModel):
    """What identifies a choice: its category and normalized value."""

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


class ClothingChoice(BaseModel):
    """An unstamped choice, as the user states it."""

    model_config = _MODEL

    category: ClothingCategory
    value: Annotated[str, StringConstraints(max_length=MAX_VALUE_LENGTH)]
    polarity: ClothingPolarity

    @model_validator(mode="after")
    def _normalized(self) -> Self:
        value = normalize_value(self.category, self.value)
        if not value:
            raise ValueError("value must not be empty")
        if value != self.value:
            object.__setattr__(self, "value", value)
        return self

    @property
    def identity(self) -> tuple[str, str]:
        return _identity(self.category, self.value)


class ClothingPreference(ClothingChoice):
    """A choice the user confirmed at `confirmed_at`."""

    confirmed_at: AwareDatetime


class ClothingPreferences(BaseModel):
    """Everything stated directly; empty until the user states something."""

    model_config = _MODEL

    department: ShoppingDepartment | None = None
    department_confirmed_at: AwareDatetime | None = None
    choices: tuple[ClothingPreference, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.department is None) != (self.department_confirmed_at is None):
            raise ValueError("a department and its confirmation come together")
        keys = [c.identity for c in self.choices]
        if len(set(keys)) != len(keys):
            raise ValueError("one polarity per characteristic")
        return self

    @property
    def is_empty(self) -> bool:
        return self.department is None and not self.choices


class ClothingPreferenceChange(BaseModel):
    """A typed edit; applied to the latest stored preferences, never to a copy."""

    model_config = _MODEL

    set_department: ShoppingDepartment | None = None
    clear_department: bool = False
    upsert: tuple[ClothingChoice, ...] = ()
    remove: tuple[ClothingKey, ...] = ()
    clear: bool = False

    @model_validator(mode="after")
    def _not_contradictory(self) -> Self:
        if self.set_department is not None and self.clear_department:
            raise ValueError("cannot set and clear the department together")
        if self.clear and (self.upsert or self.remove):
            raise ValueError("clear cannot be combined with upsert or remove")
        polarity: dict[tuple[str, str], str] = {}
        for choice in self.upsert:
            if polarity.setdefault(choice.identity, choice.polarity) != choice.polarity:
                raise ValueError("a characteristic cannot take two polarities")
        if {k.identity for k in self.remove} & polarity.keys():
            raise ValueError("cannot upsert and remove the same characteristic")
        return self


def apply_clothing_change(
    old: ClothingPreferences, change: ClothingPreferenceChange, now: datetime
) -> ClothingPreferences:
    """The preferences after `change`; stamps of untouched choices are kept.

    `clear` drops the choices only; the department has `clear_department`.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a timezone")
    department = old.department
    stamp = old.department_confirmed_at
    if change.clear_department:
        department, stamp = None, None
    elif change.set_department is not None:
        department, stamp = change.set_department, now
    held = {} if change.clear else {c.identity: c for c in old.choices}
    for key in change.remove:
        held.pop(key.identity, None)
    for choice in change.upsert:
        held[choice.identity] = ClothingPreference(
            category=choice.category,
            value=choice.value,
            polarity=choice.polarity,
            confirmed_at=now,
        )
    return ClothingPreferences(
        department=department,
        department_confirmed_at=stamp,
        choices=tuple(held.values()),
    )
