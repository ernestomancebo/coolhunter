from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.description import Description

_MODEL = ConfigDict(frozen=True, extra="forbid")


class Listing(BaseModel):
    model_config = _MODEL

    title: str
    price: Decimal | None
    currency: str | None
    merchant: str | None
    thumbnail_url: str
    link: str
    position: int


class Search(BaseModel):
    model_config = _MODEL

    description: Description
    gl: str
    hl: str
    engine: str
    listings: tuple[Listing, ...]
