"""Response schemas of POST /v1/match.

Separate from the domain models on purpose: nothing here can carry a crop reference,
a crop hash, photo bytes or a file name, whatever the domain gains later.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.match import (
    GarmentResult,
    Match,
    MatchReport,
    PersonResult,
    Versions,
)
from coolhunter_api.domain.photo import Box, Person

_MODEL = ConfigDict(extra="forbid", populate_by_name=True)


class BoxOut(BaseModel):
    model_config = _MODEL

    x1: float
    y1: float
    x2: float
    y2: float

    @classmethod
    def of(cls, box: Box) -> BoxOut:
        return cls(x1=box.x1, y1=box.y1, x2=box.x2, y2=box.y2)


class PersonOut(BaseModel):
    model_config = _MODEL

    index: int
    box: BoxOut
    score: float

    @classmethod
    def of(cls, person: Person) -> PersonOut:
        return cls(index=person.index, box=BoxOut.of(person.box), score=person.score)


class AssociationOut(BaseModel):
    model_config = _MODEL

    status: str
    share: float
    reason: str


class MatchOut(BaseModel):
    model_config = _MODEL

    title: str
    price: str | None
    currency: str | None
    merchant: str | None
    thumbnail_url: str
    link: str
    score: float

    @classmethod
    def of(cls, match: Match) -> MatchOut:
        listing = match.listing
        return cls(
            title=listing.title,
            price=None if listing.price is None else str(listing.price),
            currency=listing.currency,
            merchant=listing.merchant,
            thumbnail_url=listing.thumbnail_url,
            link=listing.link,
            score=match.score,
        )


class GarmentOut(BaseModel):
    model_config = _MODEL

    id: str
    class_: str = Field(alias="class")
    score: float
    box: BoxOut
    polygon: list[list[float]]
    region: str
    association: AssociationOut
    description: str | None
    matches: list[MatchOut]

    @classmethod
    def of(cls, result: GarmentResult) -> GarmentOut:
        garment: Garment = result.garment
        association = garment.association
        return cls(
            id=garment.id,
            class_=garment.class_name,
            score=garment.score,
            box=BoxOut.of(garment.box),
            polygon=[[x, y] for x, y in garment.polygon],
            region=garment.region,
            association=AssociationOut(
                status=association.status,
                share=association.share,
                reason=association.reason,
            ),
            description=None if result.description is None else result.description.text,
            matches=[MatchOut.of(m) for m in result.matches],
        )


class PersonResultOut(BaseModel):
    model_config = _MODEL

    person: PersonOut
    garments: list[GarmentOut]

    @classmethod
    def of(cls, result: PersonResult) -> PersonResultOut:
        return cls(
            person=PersonOut.of(result.person),
            garments=[GarmentOut.of(g) for g in result.garments],
        )


class EmbedderOut(BaseModel):
    model_config = _MODEL

    name: str
    revision: str


class VersionsOut(BaseModel):
    model_config = _MODEL

    segmenter: str
    embedders: list[EmbedderOut]
    vlm_model: str
    search_engine: str

    @classmethod
    def of(cls, versions: Versions) -> VersionsOut:
        return cls(
            segmenter=versions.segmenter,
            embedders=[EmbedderOut(name=n, revision=r) for n, r in versions.embedders],
            vlm_model=versions.vlm_model,
            search_engine=versions.search_engine,
        )


class MatchResponse(BaseModel):
    model_config = _MODEL

    people: list[PersonResultOut]
    unassigned: list[GarmentOut]
    notes: list[str]
    versions: VersionsOut

    @classmethod
    def from_report(cls, report: MatchReport) -> MatchResponse:
        return cls(
            people=[PersonResultOut.of(p) for p in report.people],
            unassigned=[GarmentOut.of(g) for g in report.unassigned],
            notes=list(report.notes),
            versions=VersionsOut.of(report.versions),
        )
