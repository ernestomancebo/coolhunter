"""Progressive profile enrichment: the one question worth asking next, and which
stated facts may be kept.

A garment search runs as soon as it can. What it still lacks is a gap: a required
one (where to ship, or the currency of a price cap) stops the search and is asked
first; an optional one (shopping department, the size for the garment's class, a
colour or style, a budget) is asked after results, one at a time, never for a
search for someone else and never again once declined for the same task.

A fact proposed for the profile is kept only with its evidence: a literal span of
the shopper's latest message (which is also the answer to the question asked), the
words checked against the value proposed. A size needs its garment class named in
the message or a pending question about that class's size. Facts scoped to the
search change only the search, never the profile. Nothing here reads the clock or
does input or output.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.application.currency import currencies_in
from coolhunter_api.application.facts import apply_stated
from coolhunter_api.application.garment_search_context import (
    LastSearch,
    NeedCountry,
    NeedCurrency,
    resolve_garment_search,
)
from coolhunter_api.application.ports import (
    StatedBudget,
    StatedFacts,
    StatedMeasurements,
    StatedSize,
)
from coolhunter_api.domain.catalog import GarmentRequest
from coolhunter_api.domain.clothing_preferences import (
    ClothingPreferenceChange,
    apply_clothing_change,
    normalize_value,
)
from coolhunter_api.domain.country import countries_named, usual_currency
from coolhunter_api.domain.profile import CurrencyFact, Profile

_MODEL = ConfigDict(frozen=True, extra="forbid")

GapField = Literal[
    "country", "currency", "department", "size", "colour", "budget", "style"
]
EvidenceField = Literal[
    "country",
    "currency",
    "department",
    "size",
    "colour",
    "budget",
    "style",
    "gender",
    "measurement",
    "match",
    "material",
    "silhouette",
    "aesthetic",
    "brand",
    "season",
    "forget",
]
# a span longer than this is not a span of what was said, it is a paraphrase
MAX_EVIDENCE_CHARS = 200


class ProfileGap(BaseModel):
    """One missing detail, and whether the search cannot run without it."""

    model_config = _MODEL

    field: GapField
    garment_class: str | None = None
    required: bool = False


class PendingGarmentSearch(BaseModel):
    """The garment task in progress in one conversation: what was asked, the search
    it last ran, the question waiting for an answer, and the questions declined."""

    model_config = _MODEL

    request: GarmentRequest
    last: LastSearch | None = None
    question: ProfileGap | None = None
    suppressed: frozenset[str] = frozenset()


class StatedEvidence(BaseModel):
    """The words of the shopper's latest message a proposed fact rests on."""

    model_config = _MODEL

    field: EvidenceField
    literal_text: str = Field(max_length=MAX_EVIDENCE_CHARS)


class ProfileFactBatch(BaseModel):
    """Facts proposed together: for the profile (`self`) or for this search only."""

    model_config = _MODEL

    facts: StatedFacts = StatedFacts()
    clothing: ClothingPreferenceChange | None = None
    scope: Literal["self", "search"] = "self"
    evidence: tuple[StatedEvidence, ...] = ()


FactKind = Literal[
    "size", "budget", "match", "country", "measurement", "gender", "currency"
]
_MEASUREMENTS = {
    "height": "height_cm",
    "chest": "chest_cm",
    "waist": "waist_cm",
    "hips": "hips_cm",
    "inseam": "inseam_cm",
}


def one_fact_batch(
    kind: FactKind,
    value: str,
    garment: str | None = None,
    currency: str | None = None,
    evidence: str | None = None,
) -> ProfileFactBatch:
    """The batch save_profile_fact proposes for one fact, its evidence `evidence`
    or else the value itself; a ValueError or ValidationError refuses it."""
    return ProfileFactBatch(
        facts=_one_fact(kind, value, garment, currency),
        evidence=(StatedEvidence(field=kind, literal_text=evidence or value),),
    )


def _one_fact(
    kind: str, value: str, garment: str | None, currency: str | None
) -> StatedFacts:
    match kind:
        case "size":
            if not garment:
                raise ValueError("a size needs its garment class")
            return StatedFacts(
                sizes=(StatedSize(garment_class=garment.strip().lower(), value=value),)
            )
        case "budget":
            if not currency:
                raise ValueError("a budget needs its currency code")
            return StatedFacts(
                budget=StatedBudget(
                    kind="max_price",
                    max_price=Decimal(value),
                    currency=currency.upper(),
                )
            )
        case "match":
            if value not in ("exact", "style"):
                raise ValueError("match is exact or style")
            return StatedFacts(match=value)  # type: ignore[arg-type]
        case "country":
            return StatedFacts(country=value.upper())
        case "gender":
            return StatedFacts(gender=value.strip().lower())  # type: ignore[arg-type]
        case "currency":
            return StatedFacts(currency=value.strip().upper())
        case "measurement":
            if garment not in _MEASUREMENTS:
                raise ValueError("name the measurement")
            return StatedFacts(
                measurements=StatedMeasurements(
                    **{_MEASUREMENTS[garment]: Decimal(value)}
                )
            )
    raise ValueError("unknown kind")


# --- the next question


def next_gap(
    profile: Profile,
    pending: PendingGarmentSearch,
    *,
    search_succeeded: bool,
    now: datetime,
) -> ProfileGap | None:
    """The one question to ask about `pending`, or None, at `now`.

    Required gaps come first and do not wait for results; optional ones are asked
    only after results, only for the shopper's own search, and in the order
    department, the size for the garment's class, a colour or style, a budget.
    """
    request = pending.request.model_copy(update={"more": False})
    resolved = resolve_garment_search(request, profile, None)
    if isinstance(resolved, NeedCountry):
        return ProfileGap(field="country", required=True)
    if isinstance(resolved, NeedCurrency):
        return ProfileGap(field="currency", required=True)
    if not search_succeeded or request.scope != "self":
        return None
    for gap in _optional_gaps(profile, request, now):
        if gap.field not in pending.suppressed:
            return gap
    return None


def _optional_gaps(
    profile: Profile, request: GarmentRequest, now: datetime
) -> Iterable[ProfileGap]:
    prefs = profile.clothing_preferences
    if (
        request.department is None
        and prefs.department is None
        and profile.gender is None
    ):
        yield ProfileGap(field="department")
    garment = request.garment_class
    if garment is not None and not request.sizes and not profile.sizes_for(garment):
        yield ProfileGap(field="size", garment_class=garment)
    liked_colour = any(
        c.category == "colour" and c.polarity == "like" for c in prefs.choices
    )
    if request.colour is None and not liked_colour:
        if profile.colour is None:
            yield ProfileGap(field="colour")
        elif not _has_style(profile):
            # a known season already ranks the shades: ask about the style instead
            yield ProfileGap(field="style")
    if profile.budget is None and profile.live_pending_budget(now) is None:
        # an amount that waited too long for its currency is asked for again
        yield ProfileGap(field="budget")


def _has_style(profile: Profile) -> bool:
    return profile.personal_style is not None or any(
        c.category in ("aesthetic", "silhouette", "material")
        for c in profile.clothing_preferences.choices
    )


# --- evidence


_CLASS_WORDS: dict[str, frozenset[str]] = {
    "bag": frozenset({"bag", "bags", "handbag", "purse", "tote", "backpack"}),
    "belt": frozenset({"belt", "belts"}),
    "footwear": frozenset(
        {
            "shoe",
            "shoes",
            "sneaker",
            "sneakers",
            "trainers",
            "boot",
            "boots",
            "heels",
            "sandals",
            "loafers",
            "footwear",
        }
    ),
    "outer": frozenset(
        {
            "jacket",
            "jackets",
            "coat",
            "coats",
            "blazer",
            "blazers",
            "parka",
            "outerwear",
            "bomber",
            "trench",
        }
    ),
    "dress": frozenset({"dress", "dresses", "gown", "gowns"}),
    "sunglasses": frozenset({"sunglasses", "shades"}),
    "pants": frozenset(
        {"pants", "trousers", "jeans", "chinos", "slacks", "bottoms", "leggings"}
    ),
    "top": frozenset(
        {
            "top",
            "tops",
            "shirt",
            "shirts",
            "t-shirt",
            "tshirt",
            "tee",
            "tees",
            "polo",
            "sweater",
            "sweaters",
            "jumper",
            "hoodie",
            "blouse",
            "cardigan",
        }
    ),
    "shorts": frozenset({"shorts"}),
    "skirt": frozenset({"skirt", "skirts"}),
    "headwear": frozenset({"hat", "hats", "cap", "caps", "beanie", "headwear"}),
    "scarf/tie": frozenset({"scarf", "scarves", "tie", "ties"}),
}
_SIZE_WORDS = {
    "extra small": "xs",
    "small": "s",
    "medium": "m",
    "large": "l",
    "extra large": "xl",
}
_DEPARTMENT_WORDS: dict[str, frozenset[str]] = {
    "mens": frozenset({"men", "mens", "menswear", "man", "male"}),
    "womens": frozenset({"women", "womens", "womenswear", "woman", "female", "ladies"}),
    "any": frozenset({"any", "both", "across", "either", "all", "everything"}),
    "unisex": frozenset({"unisex"}),
}


_GENDER_WORDS: dict[str, frozenset[str]] = {
    "female": frozenset({"woman", "female", "girl", "lady", "she"}),
    "male": frozenset({"man", "male", "guy", "boy", "he"}),
    "non-binary": frozenset({"non-binary", "nonbinary", "enby", "nb", "genderqueer"}),
}
_MATCH_WORDS: dict[str, frozenset[str]] = {
    "exact": frozenset({"exact", "exactly", "identical", "same", "precisely"}),
    "style": frozenset({"style", "similar", "alike", "vibe", "look"}),
}
_RELATIONS = (
    "brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|partner|"
    "boyfriend|girlfriend|fianc[eé]e?|son|daughter|kids?|child|children|baby|"
    "grandma|grandpa|grandmother|grandfather|grandparents?|aunt|uncle|cousin|"
    "niece|nephew|friend|boss|colleague|coworker|team"
)
# conservative: a message matching one of these speaks of someone else
_SOMEONE_ELSE = tuple(
    re.compile(pattern)
    for pattern in (
        rf"\bfor (?:my|his|her|their|our|a) (?:\w+ )?(?:{_RELATIONS})\b",
        rf"\b(?:my|his|her|their|our) (?:{_RELATIONS})(?:'s)? (?:is|wears|needs|likes|prefers|size)\b",
        r"\b(?:gift|present)\b",
        r"\bfor (?:him|her|them)\b",
        r"\b(?:he|she|they)(?:'s| is| are| wears| wear| likes| prefers)\b",
    )
)


def names_someone_else(message: str) -> bool:
    """Whether the message plainly speaks of another person (a relation, a gift,
    him or her): its facts are not the shopper's own to save. Plain rules, no
    model; a message that only speaks of "me" never matches."""
    plain = _plain(message)
    return any(pattern.search(plain) for pattern in _SOMEONE_ELSE)


def _plain(text: str) -> str:
    return " ".join(text.replace("’", "'").casefold().split())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w-]+", _plain(text).replace("'", "")))


# what a copied span may carry at its ends that the message need not have
_EDGE_PUNCTUATION = " .,;:!?\"'()"


def _said(span: str, text: str) -> bool:
    """`span` occurs in `text` as whole words, case, spacing and the punctuation at
    its ends aside (a span copied with the full stop of its sentence still counts)."""
    span = _plain(span).strip(_EDGE_PUNCTUATION)
    if not span:
        return False
    # an apostrophe joins a word: the "m" of "I'm" is not a size
    pattern = rf"(?<![\w']){re.escape(span)}(?![\w'])"
    return re.search(pattern, _plain(text)) is not None


def _amounts(text: str) -> set[Decimal]:
    return {Decimal(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}


def _number_in(value: Decimal, span: str) -> bool:
    return value in _amounts(span)


def _size_in(value: str, span: str) -> bool:
    wanted = _plain(value)
    if _said(wanted, span):
        return True
    return any(
        _said(word, span) and letter == wanted for word, letter in _SIZE_WORDS.items()
    )


def _value_in(category: str, value: str, span: str) -> bool:
    if _said(value, span):
        return True
    words = _words(span)
    parts = [p for p in re.split(r"[^\w]+", normalize_value(category, value)) if p]
    return any(len(p) >= 3 and p.casefold() in words for p in parts)


def unsupported(
    batch: ProfileFactBatch,
    message: str,
    *,
    question: ProfileGap | None,
    scope: Literal["self", "other"] = "self",
    waiting: Decimal | None = None,
) -> tuple[str, ...]:
    """The proposed fields the latest message does not support; empty when all are.

    `question` is the question the message answers; `scope` the pending search's
    (or this turn's), so nothing personal is kept while shopping for someone else
    or when the message speaks of someone else. Each span must state its value;
    a budget's amount may instead be `waiting`, the amount the profile keeps
    waiting for its currency (stated, and checked, in an earlier message), when
    the message states no other amount; with another amount stated, a currency
    alone (which would complete the waiting one) is refused too.
    """
    if batch.scope == "search":
        return ()
    if names_someone_else(message):
        scope = "other"
    spans: dict[str, list[str]] = {}
    for evidence in batch.evidence:
        if _said(evidence.literal_text, message):
            spans.setdefault(evidence.field, []).append(evidence.literal_text)
    refused: list[str] = []

    def check(field: str, fits: bool = True) -> None:
        if scope != "self" or not fits or field not in spans:
            refused.append(field)

    def any_span(field: str, test: Any) -> bool:
        return any(test(span) for span in spans.get(field, ()))

    facts = batch.facts
    if facts.season is not None:
        # the colour study decides the season, never a chat message
        refused.append("season")
    if facts.forget or facts.forget_sizes or facts.confirm:
        refused.append("forget")
    if facts.country is not None:
        country = facts.country
        check("country", any_span("country", lambda s: country in countries_named(s)))
    # an amount the message states other than the one waiting is a different
    # budget: it never completes the waiting one
    other_amount = waiting is not None and bool(_amounts(message) - {waiting})
    if facts.currency is not None:
        currency = facts.currency
        check(
            "currency",
            any_span("currency", lambda s: currency in currencies_in(s))
            and not (other_amount and facts.budget is None),
        )
    if facts.gender is not None:
        gender = facts.gender
        check(
            "gender",
            any_span(
                "gender",
                lambda s: (
                    bool(_words(s) & _GENDER_WORDS[gender])
                    and not any(
                        _words(s) & words
                        for other, words in _GENDER_WORDS.items()
                        if other != gender
                    )
                ),
            ),
        )
    if facts.match is not None:
        match = facts.match
        check(
            "match",
            any_span("match", lambda s: bool(_words(s) & _MATCH_WORDS[match])),
        )
    if facts.budget is not None:
        price, code = facts.budget.max_price, facts.budget.currency
        # its currency, when given, must be one the message names ("80 dollars"
        # names none: ask which); the amount is said, or is the one waiting
        named = code is None or any(
            code in currencies_in(span)
            for span in (*spans.get("budget", ()), *spans.get("currency", ()))
        )
        said = (
            price is None
            or any_span("budget", lambda s: _number_in(price, s))
            or (code is not None and price == waiting and not other_amount)
        )
        check("budget", named and said)
    if facts.measurements is not None:
        numbers = facts.measurements.model_dump(exclude_none=True).values()
        check(
            "measurement",
            all(
                any_span("measurement", lambda s, n=n: _number_in(n, s))
                for n in numbers
            ),
        )
    for size in facts.sizes:
        class_known = (
            question is not None
            and question.field == "size"
            and question.garment_class == size.garment_class
        ) or bool(_words(message) & _CLASS_WORDS.get(size.garment_class, frozenset()))
        check(
            "size",
            class_known and any_span("size", lambda s, v=size.value: _size_in(v, s)),
        )
    clothing = batch.clothing
    if clothing is not None:
        if clothing.clear:
            # wiping every choice is for My Profile, where it can be seen first
            refused.append("clear")
        department = clothing.set_department
        if department is not None:
            check(
                "department",
                any_span(
                    "department",
                    lambda s: bool(_words(s) & _DEPARTMENT_WORDS[department]),
                ),
            )
        if clothing.clear_department:
            check("department")
        for choice in (*clothing.upsert, *clothing.remove):
            check(
                choice.category,
                any_span(
                    choice.category,
                    lambda s, c=choice: _value_in(c.category, c.value, s),
                ),
            )
    return tuple(dict.fromkeys(refused))


# --- applying


def waiting_amount(profile: Profile, now: datetime) -> Decimal | None:
    """The amount of the budget waiting for its currency at `now`, if any."""
    waiting = profile.live_pending_budget(now)
    return None if waiting is None else waiting.max_price


def apply_confirmed_batch(
    profile: Profile, batch: ProfileFactBatch, now: datetime
) -> Profile:
    """The profile with a checked batch applied; a search-scoped batch changes nothing.

    A newly confirmed country brings its usual currency as an editable default,
    only when no currency was ever chosen and none is stated in the batch. A
    stated currency completes a budget still waiting for one
    (`Profile.live_pending_budget`); an expired one is dropped.
    """
    if batch.scope == "search":
        return profile
    profile = profile.without_expired_pending(now)
    chosen_currency = profile.currency is not None
    result = apply_stated(profile, batch.facts, now)
    if batch.clothing is not None:
        result = result.model_copy(
            update={
                "clothing_preferences": apply_clothing_change(
                    result.clothing_preferences, batch.clothing, now
                )
            }
        )
    waiting = profile.live_pending_budget(now)
    stated = batch.facts.currency
    if waiting is not None and stated is not None and result.budget is None:
        # the currency answers the budget kept waiting for it
        result = result.set(waiting.with_currency(stated, now), now)
    country = batch.facts.country
    if country is not None and batch.facts.currency is None and not chosen_currency:
        code = usual_currency(country)
        if code is not None:
            result = result.set(CurrencyFact(code=code, confirmed_at=now), now)
    return result


def refined_request(request: GarmentRequest, batch: ProfileFactBatch) -> GarmentRequest:
    """The pending request after a batch, run again from the first page.

    A search-scoped batch states this search's own constraints; a saved liked
    colour also narrows the search it was given for, when it named no colour.
    Everything else saved reaches the search through the profile.
    """
    update: dict[str, Any] = {"more": False}
    clothing = batch.clothing
    liked = [
        c.value
        for c in (clothing.upsert if clothing else ())
        if c.category == "colour" and c.polarity == "like"
    ]
    if batch.scope == "search":
        facts = batch.facts
        if facts.country is not None:
            update["country"] = facts.country
        if facts.currency is not None:
            update["currency"] = facts.currency
        if facts.sizes:
            update["sizes"] = tuple(s.value for s in facts.sizes)
        if facts.budget is not None and facts.budget.max_price is not None:
            update["max_price"] = facts.budget.max_price
            if facts.budget.currency is not None:
                update["currency"] = facts.budget.currency
        if clothing is not None and clothing.set_department is not None:
            update["department"] = clothing.set_department
        if liked:
            update["colour"] = liked[0]
    elif len(liked) == 1 and request.colour is None:
        update["colour"] = liked[0]
    return request.model_copy(update=update)
