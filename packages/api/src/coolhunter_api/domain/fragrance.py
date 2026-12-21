"""Provider-independent fragrance identity and olfactory evidence."""

import re
import unicodedata
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

_MODEL = ConfigDict(frozen=True, extra="forbid")

# The provider's enum-valued inputs, as its tool schemas define them.
FragranceGender = Literal["men", "women", "unisex"]
FragranceSeason = Literal["spring", "summer", "autumn", "winter"]
FragranceOccasion = Literal[
    "daytime", "office", "casual", "evening", "date night", "special occasion"
]
FragranceStyle = Literal[
    "aquatic",
    "boozy",
    "clean",
    "creamy",
    "dark",
    "floral",
    "fresh",
    "citrusy",
    "fruity",
    "gourmand",
    "green",
    "leathery",
    "musky",
    "powdery",
    "sensual",
    "smoky",
    "spicy",
    "sweet",
    "woody",
]
FragranceSteer = Literal[
    "fresher", "sweeter", "darker", "lighter", "longer_lasting", "more_projection"
]
FragranceCloseness = Literal["very close", "similar vibe", "same spirit"]

# A provider id: what the provider's own ids look like; anything else is not one.
PROVIDER_ID = re.compile(r"^[a-zA-Z0-9_-]{1,120}$")


def is_provider_id(text: str) -> bool:
    return PROVIDER_ID.fullmatch(text) is not None


class NotePyramid(BaseModel):
    model_config = _MODEL
    top: tuple[str, ...] | None = None
    heart: tuple[str, ...] | None = None
    base: tuple[str, ...] | None = None


class FragranceProfile(BaseModel):
    model_config = _MODEL
    id: str
    house: str
    name: str
    concentration: str | None = None
    family: str | None = None
    accords: tuple[str, ...] | None = None
    key_notes: tuple[str, ...] | None = None
    pyramid: NotePyramid | None = None
    occasions: tuple[str, ...] | None = None
    projection: int | None = None
    longevity: int | None = None
    character: str | None = None
    source_url: str | None = None
    year: int | None = None
    audience: Literal["men", "women", "unisex"] | None = None
    seasons: tuple[str, ...] | None = None
    styles: tuple[str, ...] | None = None
    other_versions: tuple[str, ...] | None = None


class FragranceRef(BaseModel):
    """What a person named: a fragrance as they said it, not a provider record."""

    model_config = _MODEL
    name: str | None = None
    house: str | None = None
    concentration: str | None = None
    provider_id: str | None = None

    @model_validator(mode="after")
    def _names_something(self) -> FragranceRef:
        if not (self.name and self.name.strip()) and not self.provider_id:
            raise ValueError("a fragrance ref needs a name or a provider id")
        return self


class FragrancePage(BaseModel):
    model_config = _MODEL
    items: tuple[FragranceProfile, ...]
    next_cursor: str | None
    total: int | None
    # what the provider recognised of the likes and avoided notes it was given
    recognised_likes: tuple[str, ...] = ()
    recognised_avoided_notes: tuple[str, ...] = ()
    # the provider loosened the filters to find these
    relaxed: bool = False
    # the picks are generic, not personalised: nothing the person gave was recognised
    generic: bool = False


class FragranceLookup(BaseModel):
    """The answer to a named lookup.

    "assumed_concentration" means the person named no concentration and the
    provider picked one, so the profile must not be presented as their choice.
    "other_version" means the provider has the fragrance but not the
    concentration asked for: the profile is a candidate to offer, never the
    answer. "not_found" means the provider has no such fragrance.
    """

    model_config = _MODEL
    status: Literal["found", "assumed_concentration", "other_version", "not_found"]
    profile: FragranceProfile | None


class Alternative(BaseModel):
    model_config = _MODEL
    profile_id: str
    name: str
    house: str
    closeness: str
    why: str


class FragranceComparison(BaseModel):
    model_config = _MODEL
    perfumes: tuple[FragranceProfile, ...]
    shared_notes: tuple[str, ...]
    unique_notes: Mapping[str, tuple[str, ...]]
    shared_accords: tuple[str, ...]
    differences: tuple[str, ...]
    closeness: str | None


# Concentration vocabulary shared with the REST adapter's names; kept here
# because the domain must not import infrastructure.
CONCENTRATIONS = {
    "EDP": "Eau de parfum",
    "EDT": "Eau de toilette",
    "EDC": "Eau de cologne",
    "EXTRAIT": "Extrait",
    "PARFUM": "Parfum",
}

# Words that name a concentration at the end of a fragrance name, longest first.
_NAME_PHRASES = (
    ("extrait de parfum", "EXTRAIT"),
    ("eau de parfum", "EDP"),
    ("eau de toilette", "EDT"),
    ("eau de cologne", "EDC"),
    ("cologne", "EDC"),
    ("extrait", "EXTRAIT"),
    ("parfum", "PARFUM"),
    ("edp", "EDP"),
    ("edt", "EDT"),
    ("edc", "EDC"),
)
_CODE_BY_TEXT = {
    **{code.casefold(): code for code in CONCENTRATIONS},
    **{label.casefold(): code for code, label in CONCENTRATIONS.items()},
    "extrait de parfum": "EXTRAIT",
    "cologne": "EDC",
}


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.casefold()).split())


def _concentration_code(text: str | None) -> str | None:
    if not text or not _fold(text):
        return None
    folded = _fold(text)
    return _CODE_BY_TEXT.get(folded, folded)


def _split_name(name: str) -> tuple[str, str | None]:
    """The name without a trailing concentration phrase, and that phrase's code."""
    folded = _fold(name)
    for phrase, code in _NAME_PHRASES:
        if folded == phrase:
            break
        if folded.endswith(" " + phrase):
            return folded[: -len(phrase) - 1], code
    return folded, None


def names_concentration(name: str) -> bool:
    """Whether the name ends in a concentration phrase ("... Eau de Parfum", "... EDT")."""
    return _split_name(name)[1] is not None


def matches_fragrance(profile: FragranceProfile, ref: FragranceRef) -> bool:
    """Whether the profile is the same fragrance as the ref, in any concentration.

    The house (when the ref gives one) and the name must be equal once a
    trailing concentration phrase is removed from each. A flanker is another name.
    A ref with a provider id matches only that id.
    """
    if ref.provider_id is not None:
        return ref.provider_id == profile.id
    if ref.house is not None and _fold(ref.house) != _fold(profile.house):
        return False
    return _split_name(ref.name or "")[0] == _split_name(profile.name)[0]


def matches_identity(profile: FragranceProfile, ref: FragranceRef) -> bool:
    """Whether the profile is the very fragrance the person named.

    Rule. Text is compared casefolded, without accents or punctuation.
    - With a ref provider_id, the profile matches only when its id is equal.
    - Otherwise the house (when the ref gives one) and the name must be equal
      once a trailing concentration phrase ("Eau de Parfum", "EDT", ...) is
      removed from each; a flanker such as "Sauvage Elixir" is a different
      name, so it never matches "Sauvage".
    - The ref's concentration is its concentration field, else the phrase in
      its name; a field and a phrase that disagree never match. Codes and names
      are one vocabulary ("EDP" equals "Eau de parfum").
    - When the ref has a concentration, the profile's must equal it, taken from
      the profile's concentration field, else from the phrase in its name.
    - When the ref has no concentration it names the bare fragrance, and the
      profile matches only if its name carries no concentration phrase. A
      profile such as "Sauvage Eau de Parfum" is one chosen concentration, so
      it is never presented as what a bare "Sauvage" asked for (the lookup
      reports it as an assumed concentration instead).
    """
    if ref.provider_id is not None:
        return ref.provider_id == profile.id
    if ref.house is not None and _fold(ref.house) != _fold(profile.house):
        return False
    ref_base, ref_phrase = _split_name(ref.name or "")
    profile_base, profile_phrase = _split_name(profile.name)
    if ref_base != profile_base:
        return False
    field = _concentration_code(ref.concentration)
    if field and ref_phrase and field != ref_phrase:
        return False
    wanted = field or ref_phrase
    if wanted is None:
        return profile_phrase is None
    actual = _concentration_code(profile.concentration) or profile_phrase
    if profile_phrase and actual != profile_phrase:
        return False
    return actual == wanted
