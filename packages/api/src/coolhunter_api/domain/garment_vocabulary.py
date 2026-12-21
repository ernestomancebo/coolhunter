"""The garment characteristics a ranking names: a category and a
normalized value, matched against the style quiz's vocabulary.

A value that is a quiz option's label or slug becomes that option's slug, so
"Silk and satin" and the quiz's materials.silk-satin are the same characteristic.
Anything else stays free text. Nothing here reads the clock.
"""

from __future__ import annotations

from typing import Literal

from coolhunter_api.domain.style_quiz import QUIZ

ClothingCategory = Literal["colour", "material", "silhouette", "aesthetic"]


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
