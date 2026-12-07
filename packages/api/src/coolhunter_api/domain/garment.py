from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from coolhunter_api.domain.photo import Box, Person

# the groups coolhunter_core.association.REGION_GROUP reports
Region = Literal["head", "upper", "lower", "full", "feet", "accessory"]
Visibility = Literal["clear", "partial", "unclear"]

# the 12 classes the segmenter predicts (coolhunter_core.segmentation)
CLASS_NAMES = (
    "bag",
    "belt",
    "footwear",
    "outer",
    "dress",
    "sunglasses",
    "pants",
    "top",
    "shorts",
    "skirt",
    "headwear",
    "scarf/tie",
)

_MODEL = ConfigDict(frozen=True, extra="forbid")


class Association(BaseModel):
    model_config = _MODEL

    status: Literal["assigned", "unknown", "duplicate"]
    person: int | None
    share: float
    reason: str

    @model_validator(mode="after")
    def _assigned_names_a_person(self) -> Association:
        if self.status == "assigned" and self.person is None:
            raise ValueError("an assigned association must name a person")
        return self


class Garment(BaseModel):
    model_config = _MODEL

    id: str
    class_name: str
    score: float
    box: Box
    polygon: tuple[tuple[float, float], ...]
    region: Region
    association: Association
    crop_ref: str | None = None
    crop_hash: str | None = None


class Piece(Garment):
    split_from: str

    @model_validator(mode="after")
    def _id_extends_the_parent_id(self) -> Piece:
        if not self.id.startswith(self.split_from + "-s"):
            raise ValueError("a piece id must start with split_from + '-s'")
        return self


class Outfit(BaseModel):
    model_config = _MODEL

    person: Person
    garments: tuple[Garment, ...]


class PersonGarment(BaseModel):
    """A garment a describer listed for one person, before it is tied to a segmenter garment."""

    model_config = _MODEL

    class_name: str
    text: str
    visibility: Visibility

    @model_validator(mode="after")
    def _class_is_ours(self) -> PersonGarment:
        if self.class_name not in CLASS_NAMES:
            raise ValueError("class_name must be one of the 12 classes")
        return self
