"""Provider-independent fragrance identity and olfactory evidence."""

from pydantic import BaseModel, ConfigDict

_MODEL = ConfigDict(frozen=True, extra="forbid")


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
