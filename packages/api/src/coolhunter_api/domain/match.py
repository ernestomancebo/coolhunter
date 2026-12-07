from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.photo import Person

_MODEL = ConfigDict(frozen=True, extra="forbid")


class Match(BaseModel):
    model_config = _MODEL

    listing: Listing
    score: float
    rank: int


class GarmentResult(BaseModel):
    model_config = _MODEL

    garment: Garment
    description: Description | None
    matches: tuple[Match, ...]
    # every scored listing for the garment, best first; `matches` is its top-N prefix
    ranked: tuple[Match, ...] = ()
    # the cache key of the garment's search; None when it was not searched
    search_key: str | None = None


class PersonResult(BaseModel):
    model_config = _MODEL

    person: Person
    garments: tuple[GarmentResult, ...]


class Versions(BaseModel):
    model_config = _MODEL

    segmenter: str
    embedders: tuple[tuple[str, str], ...]
    vlm_model: str
    search_engine: str


class MatchReport(BaseModel):
    model_config = _MODEL

    people: tuple[PersonResult, ...]
    unassigned: tuple[GarmentResult, ...]
    notes: tuple[str, ...]
    versions: Versions
