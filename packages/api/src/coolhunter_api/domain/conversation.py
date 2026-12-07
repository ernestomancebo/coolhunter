from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_MODEL = ConfigDict(frozen=True, extra="forbid")


class ChatMessage(BaseModel):
    model_config = _MODEL

    role: Literal["person", "agent"]
    text: str = Field(min_length=1)
    at: datetime


class StoredListing(BaseModel):
    model_config = _MODEL

    id: str = Field(min_length=1)
    title: str
    price: Decimal | None = Field(gt=0)
    currency: str | None
    merchant: str | None
    link: str
    rank: int = Field(ge=1)
    score: float | None


class StoredGarment(BaseModel):
    model_config = _MODEL

    id: int = Field(ge=0)
    person_label: str = Field(min_length=1)
    class_name: str
    description: str | None
    status: Literal["found", "not_found", "refused"]
    listing_ids: tuple[str, ...]


class Correction(BaseModel):
    model_config = _MODEL

    garment_id: int
    text: str = Field(min_length=1)
    at: datetime


class Budget(BaseModel):
    model_config = _MODEL

    garment_id: int | None = None
    band_index: int | None = Field(default=None, ge=1, le=3)
    max_price: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _exactly_one_limit(self) -> Budget:
        if (self.band_index is None) == (self.max_price is None):
            raise ValueError("give exactly one of band_index or max_price")
        return self
