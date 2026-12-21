import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.domain.garment_vocabulary import ClothingKey

_MODEL = ConfigDict(frozen=True, extra="forbid")

# a Shopify Global Catalog product id
PRODUCT_ID = re.compile(r"^gid://shopify/p/[A-Za-z0-9_-]{1,64}$")


class CatalogFilters(BaseModel):
    model_config = _MODEL

    country: str = Field(pattern=r"^[A-Z]{2}$")
    max_price: Decimal | None = None
    currency: str | None = None
    sizes: tuple[str, ...] = ()
    colours: tuple[str, ...] = ()
    gender: Literal["Female", "Male", "Unisex"] | None = None


class GarmentRequest(BaseModel):
    """What one garment search asks for, typed: the current message's own
    constraints, before the saved profile fills any gap."""

    model_config = _MODEL

    description: str
    garment_class: str | None = None
    colour: str | None = None
    # the catalog gender the message itself asked for
    gender: Literal["Female", "Male", "Unisex"] | None = None
    sizes: tuple[str, ...] = ()
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    max_price: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    mode: Literal["exact", "style"] | None = None
    # "other": a search for someone else, so the shopper's own defaults stay out
    scope: Literal["self", "other"] = "self"
    exclusions: tuple[ClothingKey, ...] = ()
    verified_exclusions: bool = False
    more: bool = False


class CatalogVariant(BaseModel):
    model_config = _MODEL

    id: str
    title: str
    price: Decimal
    currency: str
    available: bool
    seller: str
    url: str
    options: Mapping[str, str]


class CatalogProduct(BaseModel):
    model_config = _MODEL

    id: str
    title: str
    image_url: str | None
    variants: tuple[CatalogVariant, ...]


class CatalogPage(BaseModel):
    model_config = _MODEL

    products: tuple[CatalogProduct, ...]
    cursor: str | None


class ProductRef(BaseModel):
    model_config = _MODEL

    product_id: str
    variant_id: str | None


class Gone(BaseModel):
    """A product the catalog no longer knows."""

    model_config = _MODEL

    ref: ProductRef
