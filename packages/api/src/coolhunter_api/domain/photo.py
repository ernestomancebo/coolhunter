from pydantic import BaseModel, ConfigDict, Field, model_validator

_MODEL = ConfigDict(frozen=True, extra="forbid")


class Box(BaseModel):
    model_config = _MODEL

    x1: float
    y1: float
    x2: float
    y2: float

    @model_validator(mode="after")
    def _corners_in_order(self) -> Box:
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("box corners must satisfy x2 > x1 and y2 > y1")
        return self


class Photo(BaseModel):
    model_config = _MODEL

    content: bytes = Field(repr=False, exclude=True)
    media_type: str
    width: int
    height: int


class Person(BaseModel):
    model_config = _MODEL

    index: int
    box: Box
    score: float
