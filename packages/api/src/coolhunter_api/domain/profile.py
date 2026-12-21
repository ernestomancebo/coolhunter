"""The shopper's Profile: the Facts it keeps about one user until they change them.

Every Fact records when the user last confirmed it. Nothing here reads the clock:
callers pass `now`, and every timestamp must carry a timezone.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from coolhunter_api.domain.fragrance_quiz import (
    SCENT_CLASSES,
    FragrancePreferences,
    normalize,
)
from coolhunter_api.domain.garment import CLASS_NAMES
from coolhunter_api.domain.style_quiz import Answer, StyleResult

_MODEL = ConfigDict(frozen=True, extra="forbid")

FactKind = Literal[
    "sizes",
    "measurements",
    "budget",
    "match",
    "colour",
    "country",
    "gender",
    "currency",
    "personal_style",
    "fragrance",
    "scents",
]
FACT_KINDS: tuple[FactKind, ...] = (
    "sizes",
    "measurements",
    "budget",
    "match",
    "colour",
    "country",
    "gender",
    "currency",
    "personal_style",
    "fragrance",
    "scents",
)

# (call) how long a Fact holds before the shopper asks whether it still does;
# None means never stale. Callers may pass their own windows to Profile.stale.
STALENESS: Mapping[FactKind, timedelta | None] = MappingProxyType(
    {
        "sizes": timedelta(days=365),
        "measurements": timedelta(days=365),
        "budget": timedelta(days=90),
        "match": timedelta(days=180),
        "colour": None,
        "country": None,
        "gender": None,
        "currency": None,
        "personal_style": None,
        "fragrance": None,
        "scents": None,
    }
)


class Season(StrEnum):
    LIGHT_SPRING = "Light Spring"
    WARM_SPRING = "Warm Spring"
    BRIGHT_SPRING = "Bright Spring"
    LIGHT_SUMMER = "Light Summer"
    COOL_SUMMER = "Cool Summer"
    SOFT_SUMMER = "Soft Summer"
    SOFT_AUTUMN = "Soft Autumn"
    WARM_AUTUMN = "Warm Autumn"
    DEEP_AUTUMN = "Deep Autumn"
    DEEP_WINTER = "Deep Winter"
    COOL_WINTER = "Cool Winter"
    BRIGHT_WINTER = "Bright Winter"


# (call) plain colour words a shop search understands, best first
PALETTES: Mapping[Season, tuple[str, ...]] = MappingProxyType(
    {
        Season.LIGHT_SPRING: (
            "peach",
            "light coral",
            "warm pink",
            "butter yellow",
            "light aqua",
            "spring mint",
            "light periwinkle",
        ),
        Season.WARM_SPRING: (
            "coral",
            "golden yellow",
            "apricot",
            "tomato red",
            "warm green",
            "turquoise",
            "grass green",
            "peach",
        ),
        Season.BRIGHT_SPRING: (
            "bright coral",
            "poppy red",
            "warm hot pink",
            "bright turquoise",
            "kelly green",
            "bright spring green",
            "sunflower yellow",
            "royal blue",
            "golden lime",
        ),
        Season.LIGHT_SUMMER: (
            "powder blue",
            "lavender",
            "soft pink",
            "cool rose",
            "cool mint",
            "periwinkle",
            "dusty aqua",
        ),
        Season.COOL_SUMMER: (
            "sky blue",
            "cool teal",
            "raspberry",
            "cool pink",
            "lavender",
            "plum",
        ),
        Season.SOFT_SUMMER: (
            "dusty rose",
            "mauve",
            "cool sage",
            "soft teal",
            "gray blue",
            "slate",
            "soft plum",
            "cool cocoa",
            "dusty blue",
        ),
        Season.SOFT_AUTUMN: (
            "muted olive",
            "muted rust",
            "muted teal",
            "sage",
            "muted terracotta",
            "dusty salmon",
            "soft gold",
        ),
        Season.WARM_AUTUMN: (
            "warm rust",
            "ochre",
            "burnt orange",
            "warm teal",
            "terracotta",
            "moss green",
        ),
        Season.DEEP_AUTUMN: (
            "warm burgundy",
            "deep moss",
            "deep warm teal",
            "deep rust",
            "deep ochre",
            "aubergine",
            "dark bronze",
            "deep warm red",
        ),
        Season.DEEP_WINTER: (
            "black cherry",
            "ruby red",
            "deep emerald",
            "deep sapphire",
            "deep purple",
            "icy pink",
        ),
        Season.COOL_WINTER: (
            "true red",
            "fuchsia",
            "magenta",
            "sapphire",
            "icy blue",
            "cool emerald",
            "icy pink",
        ),
        Season.BRIGHT_WINTER: (
            "hot pink",
            "true red",
            "electric blue",
            "cobalt",
            "vivid emerald",
            "lemon yellow",
            "royal purple",
        ),
    }
)


# (call) five neutrals per season, shown apart from the palette; never also in it
NEUTRALS: Mapping[Season, tuple[str, ...]] = MappingProxyType(
    {
        Season.LIGHT_SPRING: (
            "ivory",
            "light warm gray",
            "camel",
            "soft tan",
            "light navy",
        ),
        Season.WARM_SPRING: (
            "cream",
            "camel",
            "warm beige",
            "khaki",
            "light brown",
        ),
        Season.BRIGHT_SPRING: (
            "ivory",
            "warm gray",
            "camel",
            "navy",
            "chocolate brown",
        ),
        Season.LIGHT_SUMMER: (
            "soft white",
            "light gray",
            "light taupe",
            "rose beige",
            "light navy",
        ),
        Season.COOL_SUMMER: (
            "soft white",
            "blue gray",
            "soft navy",
            "cool taupe",
            "charcoal",
        ),
        Season.SOFT_SUMMER: (
            "soft white",
            "taupe",
            "greige",
            "rose beige",
            "soft navy",
        ),
        Season.SOFT_AUTUMN: (
            "cream",
            "taupe",
            "mushroom",
            "khaki",
            "camel",
        ),
        Season.WARM_AUTUMN: (
            "cream",
            "camel",
            "chocolate brown",
            "olive",
            "warm navy",
        ),
        Season.DEEP_AUTUMN: (
            "chocolate brown",
            "espresso",
            "deep olive",
            "warm charcoal",
            "cream",
        ),
        Season.DEEP_WINTER: (
            "black",
            "charcoal",
            "navy",
            "cool white",
            "gunmetal",
        ),
        Season.COOL_WINTER: (
            "black",
            "charcoal",
            "cool navy",
            "pure white",
            "cool gray",
        ),
        Season.BRIGHT_WINTER: (
            "black",
            "pure white",
            "navy",
            "sharp taupe",
            "icy gray",
        ),
    }
)


# how long "delete everything?" waits for its answer
FORGET_ANSWER_WINDOW = timedelta(minutes=10)


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a timezone")
    return now


SizeValue = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
]


SizeNotation = Literal["letter", "number", "waist_length"]
# (call) the order size_for prefers when a class holds several notations
_NOTATION_ORDER: tuple[SizeNotation, ...] = ("letter", "number", "waist_length")

_LETTER_SIZE = re.compile(r"^(?:\d+X[SL]|X{1,4}[SL]|[SML])$", re.IGNORECASE)
_WAIST_LENGTH_SIZE = re.compile(r"^\d{2,3}\s*[x/]\s*\d{2,3}$", re.IGNORECASE)


def classify_size(value: str) -> SizeNotation:
    """ "M", "XL", "3XL" are letter; "30x30", "32/32" waist_length; the rest number."""
    value = value.strip()
    if _LETTER_SIZE.match(value):
        return "letter"
    if _WAIST_LENGTH_SIZE.match(value):
        return "waist_length"
    return "number"


class SizeFact(BaseModel):
    """A size for one garment class, in the user's own words ("M", "EU 42", "32/32").

    A class holds one size per notation. A stored size without a notation takes
    the one `classify_size` reads from its value.
    """

    model_config = _MODEL

    garment_class: str
    value: SizeValue
    notation: SizeNotation
    confirmed_at: AwareDatetime

    @model_validator(mode="before")
    @classmethod
    def _fill_notation(cls, data: Any) -> Any:
        if isinstance(data, dict) and "notation" not in data:
            value = data.get("value")
            if isinstance(value, str):
                return {**data, "notation": classify_size(value)}
        return data

    @field_validator("garment_class")
    @classmethod
    def _class_is_ours(cls, value: str) -> str:
        if value not in CLASS_NAMES:
            raise ValueError("garment_class must be one of the 12 classes")
        return value


class Measurements(BaseModel):
    """Body measurements in centimetres; at least one, each in a plausible adult range."""

    model_config = _MODEL

    height_cm: Decimal | None = Field(default=None, ge=100, le=250)
    chest_cm: Decimal | None = Field(default=None, ge=50, le=200)
    waist_cm: Decimal | None = Field(default=None, ge=40, le=200)
    hips_cm: Decimal | None = Field(default=None, ge=50, le=200)
    inseam_cm: Decimal | None = Field(default=None, ge=40, le=120)
    confirmed_at: AwareDatetime

    @model_validator(mode="after")
    def _at_least_one(self) -> Measurements:
        if not self.named():
            raise ValueError("give at least one measurement")
        return self

    def named(self) -> tuple[tuple[str, Decimal], ...]:
        """The measurements given, as (plain name, centimetres), in a fixed order."""
        values = (
            ("height", self.height_cm),
            ("chest", self.chest_cm),
            ("waist", self.waist_cm),
            ("hips", self.hips_cm),
            ("inseam", self.inseam_cm),
        )
        return tuple((name, v) for name, v in values if v is not None)


class BudgetPreference(BaseModel):
    """Either a max price, or "middle band" (the middle Price band of the results)."""

    model_config = _MODEL

    kind: Literal["max_price", "middle_band"]
    max_price: Decimal | None = Field(default=None, gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    confirmed_at: AwareDatetime

    @field_validator("currency", mode="before")
    @classmethod
    def _upper(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _price_only_for_max_price(self) -> BudgetPreference:
        if (self.kind == "max_price") != (self.max_price is not None):
            raise ValueError("a max_price budget needs a price; middle_band has none")
        return self


class PendingBudget(BaseModel):
    """A budget stated without a currency, kept until the user names one. Not a Fact.

    The shopper asks which currency it is in; with_currency then makes the
    BudgetPreference, which checks the ISO code.
    """

    model_config = _MODEL

    kind: Literal["max_price", "middle_band"]
    max_price: Decimal | None = Field(default=None, gt=0)
    stated_at: AwareDatetime

    @model_validator(mode="after")
    def _price_only_for_max_price(self) -> PendingBudget:
        if (self.kind == "max_price") != (self.max_price is not None):
            raise ValueError("a max_price budget needs a price; middle_band has none")
        return self

    def with_currency(self, currency: str, now: datetime) -> BudgetPreference:
        return BudgetPreference(
            kind=self.kind,
            max_price=self.max_price,
            currency=currency,
            confirmed_at=_aware(now),
        )


class MatchPreference(BaseModel):
    """Whether the user usually wants the exact item or the same style."""

    model_config = _MODEL

    value: Literal["exact", "style"]
    confirmed_at: AwareDatetime


class ColourFact(BaseModel):
    """The confirmed Season; its Palette follows from it."""

    model_config = _MODEL

    season: Season
    confirmed_at: AwareDatetime

    @property
    def palette(self) -> tuple[str, ...]:
        return PALETTES[self.season]

    @property
    def neutrals(self) -> tuple[str, ...]:
        return NEUTRALS[self.season]


class CountryFact(BaseModel):
    """The country the user wants things shipped to, as an ISO 3166-1 alpha-2 code."""

    model_config = _MODEL

    code: str = Field(pattern=r"^[A-Z]{2}$")
    confirmed_at: AwareDatetime


Gender = Literal["female", "male", "non-binary"]
OnboardingStep = Literal["gender", "sizes", "colour", "shopping"]


class GenderFact(BaseModel):
    """The gender the user shops for."""

    model_config = _MODEL

    value: Gender
    confirmed_at: AwareDatetime


class CurrencyFact(BaseModel):
    """The currency the user wants prices in, as an ISO 4217 code."""

    model_config = _MODEL

    code: str = Field(pattern=r"^[A-Z]{3}$")
    confirmed_at: AwareDatetime

    @field_validator("code", mode="before")
    @classmethod
    def _upper(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class PersonalStyleFact(BaseModel):
    """The confirmed result of the style quiz, with the answers that gave it."""

    model_config = _MODEL

    version: int
    answers: tuple[Answer, ...]
    result: StyleResult
    confirmed_at: AwareDatetime


class FragranceFact(BaseModel):
    """Confirmed olfactory preferences derived from the fragrance quiz."""

    model_config = _MODEL

    version: int
    confirmed_at: AwareDatetime
    preferences: FragrancePreferences


# the most notes a shopper keeps in each list of stated scents
MAX_SCENTS = 8


class ScentNote(BaseModel):
    """A scent note as the shopper said it, with the quiz class it belongs to, if any.

    `guessed` marks a class a model proposed instead of the quiz term lists naming it.
    """

    model_config = _MODEL

    note: str
    scent_class: str | None = None
    guessed: bool = False

    @field_validator("note", mode="before")
    @classmethod
    def _normalised(cls, value: object) -> object:
        return normalize(value) if isinstance(value, str) else value

    @field_validator("note")
    @classmethod
    def _length(cls, value: str) -> str:
        if not 1 <= len(value) <= 60:
            raise ValueError("a scent note is 1 to 60 characters")
        return value

    @model_validator(mode="after")
    def _class_rules(self) -> ScentNote:
        if self.scent_class is not None and self.scent_class not in SCENT_CLASSES:
            raise ValueError("that is not a scent class")
        if self.guessed and self.scent_class is None:
            raise ValueError("only a note with a class can be guessed")
        return self


class ScentLists(BaseModel):
    """Liked and avoided notes: at most 8 each, no repeat, none in both."""

    model_config = _MODEL

    liked: tuple[ScentNote, ...] = Field(default=(), max_length=MAX_SCENTS)
    avoided: tuple[ScentNote, ...] = Field(default=(), max_length=MAX_SCENTS)

    @model_validator(mode="after")
    def _distinct(self) -> ScentLists:
        liked = [n.note for n in self.liked]
        avoided = [n.note for n in self.avoided]
        if len(set(liked)) != len(liked) or len(set(avoided)) != len(avoided):
            raise ValueError("a scent note is listed once")
        if set(liked) & set(avoided):
            raise ValueError("a scent note cannot be both liked and avoided")
        return self


class ScentsFact(ScentLists):
    """The scents a shopper stated in chat. Never held alongside the fragrance quiz."""

    confirmed_at: AwareDatetime


OnboardingOutcome = Literal["completed", "skipped"]


class OnboardedRecord(BaseModel):
    """How the user left onboarding, and when. Not a Fact."""

    model_config = _MODEL

    outcome: OnboardingOutcome
    at: AwareDatetime


Fact = (
    SizeFact
    | Measurements
    | BudgetPreference
    | MatchPreference
    | ColourFact
    | CountryFact
    | GenderFact
    | CurrencyFact
    | PersonalStyleFact
    | FragranceFact
    | ScentsFact
)

_FIELD: Mapping[type, FactKind] = MappingProxyType(
    {
        Measurements: "measurements",
        BudgetPreference: "budget",
        MatchPreference: "match",
        ColourFact: "colour",
        CountryFact: "country",
        GenderFact: "gender",
        CurrencyFact: "currency",
        PersonalStyleFact: "personal_style",
        FragranceFact: "fragrance",
        ScentsFact: "scents",
    }
)


def _stamp[F: BaseModel](fact: F, now: datetime) -> F:
    return fact.model_copy(update={"confirmed_at": now})


# how long a budget stated without its currency waits for one
PENDING_BUDGET_LIFETIME = timedelta(hours=24)


class Profile(BaseModel):
    """What the shopper knows about one user. Every operation returns a new Profile.

    `pending_budget` is a budget still waiting for its currency: not a Fact, so
    it is in no summary and leaves the Profile empty. Saving or forgetting the
    budget drops it. It waits PENDING_BUDGET_LIFETIME: read it only through
    `live_pending_budget`, which treats an older one as absent, and the next Fact
    set drops it. `forget_asked_at` is when the shopper asked "delete
    everything?" and still waits for the answer, and `forget_asked_in` the
    conversation it asked in; not Facts either. `country_asked_at` is when the
    shopper asked which country to ship to; setting any Fact clears it.
    `joined_at` and `onboarded` record when the user joined and how they left
    onboarding; not Facts either, so they leave the Profile empty.
    """

    # Unknown top-level keys are ignored on read, so a reader older than the
    # writer survives fields added later. Nested models stay strict.
    model_config = ConfigDict(frozen=True, extra="ignore")

    sizes: tuple[SizeFact, ...] = ()
    measurements: Measurements | None = None
    budget: BudgetPreference | None = None
    match: MatchPreference | None = None
    colour: ColourFact | None = None
    country: CountryFact | None = None
    pending_budget: PendingBudget | None = None
    forget_asked_at: AwareDatetime | None = None
    forget_asked_in: str | None = None
    country_asked_at: AwareDatetime | None = None
    gender: GenderFact | None = None
    currency: CurrencyFact | None = None
    personal_style: PersonalStyleFact | None = None
    fragrance: FragranceFact | None = None
    scents: ScentsFact | None = None
    joined_at: AwareDatetime | None = None
    onboarded: OnboardedRecord | None = None

    @model_validator(mode="after")
    def _one_size_per_class_and_notation(self) -> Profile:
        keys = [(s.garment_class, s.notation) for s in self.sizes]
        if len(set(keys)) != len(keys):
            raise ValueError("a profile holds one size per garment class and notation")
        return self

    @property
    def is_empty(self) -> bool:
        return not self.sizes and all(
            getattr(self, kind) is None for kind in FACT_KINDS if kind != "sizes"
        )

    def sizes_for(self, garment_class: str) -> tuple[SizeFact, ...]:
        """Every size held for the class, letter first, then number, then waist_length."""
        held = [s for s in self.sizes if s.garment_class == garment_class]
        return tuple(sorted(held, key=lambda s: _NOTATION_ORDER.index(s.notation)))

    def size_for(self, garment_class: str) -> SizeFact | None:
        return next(iter(self.sizes_for(garment_class)), None)

    def set(self, fact: Fact, now: datetime) -> Profile:
        """Save a Fact as confirmed at `now`; a size replaces only its own class
        and notation."""
        stamped = _stamp(fact, _aware(now))
        # an expired budget waiting for its currency is cleared on any write
        pending = self.live_pending_budget(now)
        if isinstance(stamped, SizeFact):
            key = (stamped.garment_class, stamped.notation)
            if all((s.garment_class, s.notation) != key for s in self.sizes):
                sizes = (*self.sizes, stamped)
            else:
                sizes = tuple(
                    stamped if (s.garment_class, s.notation) == key else s
                    for s in self.sizes
                )
            return self.model_copy(
                update={
                    "sizes": sizes,
                    "country_asked_at": None,
                    "pending_budget": pending,
                }
            )
        kind = _FIELD[type(stamped)]
        update: dict[str, object] = {
            kind: stamped,
            "country_asked_at": None,
            # a saved budget answers the one waiting
            "pending_budget": None if kind == "budget" else pending,
        }
        return self.model_copy(update=update)

    def joined(self, now: datetime) -> Profile:
        """Record when the user joined; only the first call counts."""
        now = _aware(now)
        if self.joined_at is not None:
            return self
        return self.model_copy(update={"joined_at": now})

    def mark_onboarded(self, outcome: OnboardingOutcome, now: datetime) -> Profile:
        """Record how the user left onboarding; the first record wins."""
        now = _aware(now)
        if self.onboarded is not None:
            return self
        return self.model_copy(
            update={"onboarded": OnboardedRecord(outcome=outcome, at=now)}
        )

    def ask_country(self, now: datetime) -> Profile:
        """Note that the user was asked which country to ship to, at `now`."""
        return self.model_copy(update={"country_asked_at": _aware(now)})

    def live_pending_budget(self, now: datetime) -> PendingBudget | None:
        """The budget waiting for its currency, if it was stated at most
        PENDING_BUDGET_LIFETIME before `now`; an older one counts as none."""
        pending = self.pending_budget
        if pending is None or _aware(now) - pending.stated_at > PENDING_BUDGET_LIFETIME:
            return None
        return pending

    def without_expired_pending(self, now: datetime) -> Profile:
        """The Profile with a budget that waited too long for its currency dropped."""
        if self.pending_budget is None or self.live_pending_budget(now) is not None:
            return self
        return self.model_copy(update={"pending_budget": None})

    def await_currency(self, pending: PendingBudget) -> Profile:
        """Keep a budget stated without a currency until the user names one."""
        return self.model_copy(update={"pending_budget": pending})

    def confirm(self, kind: FactKind, now: datetime) -> Profile:
        """The user says a Fact still holds; confirming a missing Fact changes nothing."""
        now = _aware(now)
        if kind == "sizes":
            return self.model_copy(
                update={"sizes": tuple(_stamp(s, now) for s in self.sizes)}
            )
        fact = getattr(self, kind)
        if fact is None:
            return self
        return self.model_copy(update={kind: _stamp(fact, now)})

    def forget(self, kind: FactKind) -> Profile:
        update: dict[str, object] = {kind: () if kind == "sizes" else None}
        if kind == "budget":
            update["pending_budget"] = None
        if kind == "country":
            update["country_asked_at"] = None
        return self.model_copy(update=update)

    def with_scents(
        self,
        *,
        liked_add: tuple[ScentNote, ...] = (),
        avoided_add: tuple[ScentNote, ...] = (),
        remove: tuple[str, ...] = (),
        now: datetime,
    ) -> Profile:
        """Add and remove stated scents; the latest statement wins.

        A note added to one list leaves the other. A list over MAX_SCENTS drops its
        oldest. Returns this Profile when nothing changes. Raises ValueError while
        the fragrance quiz is saved (the quiz supersedes stated scents; the caller
        refuses first) or when one call adds a note to both lists.
        """
        if self.fragrance is not None:
            raise ValueError("the fragrance quiz supersedes stated scents")
        if {n.note for n in liked_add} & {n.note for n in avoided_add}:
            raise ValueError("a scent note cannot be both liked and avoided")
        held = self.scents
        liked = list(held.liked) if held else []
        avoided = list(held.avoided) if held else []
        gone = {normalize(r) for r in remove}
        liked = [n for n in liked if n.note not in gone]
        avoided = [n for n in avoided if n.note not in gone]
        for adds, own, other in (
            (liked_add, liked, avoided),
            (avoided_add, avoided, liked),
        ):
            for note in adds:
                other[:] = [n for n in other if n.note != note.note]
                if note in own:
                    continue
                at = next((i for i, n in enumerate(own) if n.note == note.note), None)
                if at is None:
                    own.append(note)
                else:
                    own[at] = note
            del own[: max(0, len(own) - MAX_SCENTS)]
        if held and (tuple(liked), tuple(avoided)) == (held.liked, held.avoided):
            return self
        if not held and not liked and not avoided:
            return self
        if not liked and not avoided:
            return self.model_copy(update={"scents": None})
        fact = ScentsFact(
            liked=tuple(liked), avoided=tuple(avoided), confirmed_at=_aware(now)
        )
        return self.model_copy(update={"scents": fact})

    def ask_to_forget(self, now: datetime, conversation_id: str) -> Profile:
        """Note that the user was asked "delete everything?" at `now`, in that
        conversation."""
        return self.model_copy(
            update={"forget_asked_at": _aware(now), "forget_asked_in": conversation_id}
        )

    def awaits_forget_answer(self, now: datetime, conversation_id: str) -> bool:
        """The user was asked "delete everything?" in this conversation under
        FORGET_ANSWER_WINDOW ago."""
        at = self.forget_asked_at
        return (
            at is not None
            and self.forget_asked_in == conversation_id
            and _aware(now) - at < FORGET_ANSWER_WINDOW
        )

    def drop_forget_request(self) -> Profile:
        return self.model_copy(
            update={"forget_asked_at": None, "forget_asked_in": None}
        )

    def forget_size(self, garment_class: str) -> Profile:
        """Drop every notation of the class."""
        sizes = tuple(s for s in self.sizes if s.garment_class != garment_class)
        return self.model_copy(update={"sizes": sizes})

    def stale(
        self,
        now: datetime,
        windows: Mapping[FactKind, timedelta | None] = STALENESS,
    ) -> tuple[FactKind, ...]:
        """The kinds older than their window, in FACT_KINDS order.

        A Fact exactly at its window still holds. A kind whose window is None, or
        missing from `windows`, is never stale. One old size makes "sizes" stale.
        """
        now = _aware(now)
        stale: list[FactKind] = []
        for kind in FACT_KINDS:
            window = windows.get(kind)
            if window is None:
                continue
            if any(now - at > window for at in self._stamps(kind)):
                stale.append(kind)
        return tuple(stale)

    def _stamps(self, kind: FactKind) -> tuple[datetime, ...]:
        if kind == "sizes":
            return tuple(s.confirmed_at for s in self.sizes)
        fact = getattr(self, kind)
        return () if fact is None else (fact.confirmed_at,)

    def summary(self) -> str:
        """The Facts in plain words, for the end of a result message; "" when empty."""
        parts = [f"size {s.value} ({s.garment_class})" for s in self.sizes]
        if self.measurements is not None:
            parts += [f"{n} {_plain(v)} cm" for n, v in self.measurements.named()]
        if self.budget is not None:
            b = self.budget
            if b.max_price is not None:
                parts.append(f"under {_plain(b.max_price)} {b.currency}")
            else:
                parts.append(f"middle price band ({b.currency})")
        if self.match is not None:
            parts.append(
                "the exact item" if self.match.value == "exact" else "same style"
            )
        if self.colour is not None:
            parts.append(str(self.colour.season))
        if self.country is not None:
            parts.append(f"ships to {self.country.code}")
        if self.gender is not None:
            parts.append(self.gender.value)
        if self.currency is not None:
            parts.append(f"prices in {self.currency.code}")
        return ", ".join(parts)


def _plain(value: Decimal) -> str:
    """80 -> "80", 79.90 -> "79.90", 1E+2 -> "100"."""
    return format(value, "f")
