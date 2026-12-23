"""The `data-fragrances` chat part, built from what the shopper found.

It holds provider ids, name, house, concentration, our own reason and conflict
strings, an item status, the taste terms used, three flags and a title built
from enums. It never holds a note, a link, `character` or any provider free
text, nor the person's own words (ADR 0017): forget-me, a conversation delete
and the purge cover it because it lives in the message parts.
"""

from collections.abc import Sequence

from pydantic import JsonValue

from coolhunter_api.application.fragrance_advisor import (
    FragranceAnswer,
    FragranceRequest,
    InspectedFragrance,
)

FRAGRANCE_PART_VERSION = 1

_TITLE_CHARS = 120
_PICKS = "Fragrance picks"
_LIKE = "Fragrances like the one you named"
# a compare shows at most this many columns
_MOST_COMPARED = 3


def _title(request: FragranceRequest) -> str:
    if request.mode in ("similar", "alternatives"):
        return _LIKE
    words = [w for w in (request.occasion, request.season, request.audience) if w]
    title = _PICKS if not words else f"{_PICKS} for {', '.join(words)}"
    return title[:_TITLE_CHARS]


def results_part(
    answer: FragranceAnswer, request: FragranceRequest, *, search_id: str
) -> dict[str, JsonValue] | None:
    """The part for a find, None unless it has picks to show."""
    if answer.status != "results" or not answer.items:
        return None
    items: list[JsonValue] = [
        {
            "id": item.profile.id,
            "house": item.profile.house,
            "name": item.profile.name,
            "concentration": item.profile.concentration,
            "reasons": list(item.reasons),
            "status": "found",
        }
        for item in answer.items
    ]
    return {
        "v": FRAGRANCE_PART_VERSION,
        "kind": "results",
        "search_id": search_id,
        "title": _title(request),
        "items": items,
        "taste_used": list(answer.taste_used),
        "generic": answer.generic,
        "relaxed": answer.relaxed,
        "nothing_matched": answer.nothing_matched,
    }


def compare_part(
    items: Sequence[InspectedFragrance], *, search_id: str
) -> dict[str, JsonValue] | None:
    """The part for a compare, None unless at least two fragrances were compared."""
    kept: list[InspectedFragrance] = []
    seen: set[str] = set()
    for item in items:
        if not item.in_comparison or item.profile is None:
            continue
        if item.profile.id in seen:
            continue
        seen.add(item.profile.id)
        kept.append(item)
    kept = kept[:_MOST_COMPARED]
    if len(kept) < 2:
        return None
    columns: list[JsonValue] = []
    for item in kept:
        assert item.profile is not None
        columns.append(
            {
                "id": item.profile.id,
                "house": item.profile.house,
                "name": item.profile.name,
                "concentration": item.profile.concentration,
                "reasons": [],
                "status": item.status,
                "conflicts": list(item.conflicts),
            }
        )
    return {
        "v": FRAGRANCE_PART_VERSION,
        "kind": "compare",
        "search_id": search_id,
        "title": f"Comparing {len(kept)} fragrances",
        "items": columns,
    }
