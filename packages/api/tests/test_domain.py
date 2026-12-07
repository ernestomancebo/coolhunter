import pytest
from coolhunter_api.domain.garment import Association, Garment, Piece
from coolhunter_api.domain.photo import Box, Photo
from pydantic import ValidationError


def _box():
    return Box(x1=0, y1=0, x2=10, y2=10)


def _association():
    return Association(status="assigned", person=0, share=0.9, reason="inside")


def _garment_kwargs(id_="g1"):
    return {
        "id": id_,
        "class_name": "shirt",
        "score": 0.9,
        "box": _box(),
        "polygon": ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0)),
        "region": "upper",
        "association": _association(),
    }


def test_models_are_frozen():
    box = _box()
    with pytest.raises(ValidationError):
        box.x1 = 5


def test_photo_repr_hides_the_bytes():
    photo = Photo(content=b"SECRETBYTES", media_type="image/jpeg", width=1, height=1)
    assert "SECRETBYTES" not in repr(photo)
    assert "content" not in photo.model_dump()


@pytest.mark.parametrize(
    "corners",
    [
        {"x1": 5, "y1": 0, "x2": 5, "y2": 10},
        {"x1": 0, "y1": 10, "x2": 10, "y2": 0},
    ],
)
def test_box_rejects_inverted_corners(corners):
    with pytest.raises(ValidationError):
        Box(**corners)


def test_assigned_association_needs_a_person():
    with pytest.raises(ValidationError):
        Association(status="assigned", person=None, share=0.5, reason="x")


def test_unknown_association_may_have_no_person():
    assert Association(status="unknown", person=None, share=0.0, reason="x")


def test_piece_id_must_start_with_the_parent_prefix():
    with pytest.raises(ValidationError):
        Piece(**_garment_kwargs("other-s1"), split_from="g1")


def test_piece_is_a_garment():
    piece = Piece(**_garment_kwargs("g1-s1"), split_from="g1")
    assert isinstance(piece, Garment)


def test_region_is_one_of_the_groups_the_core_reports():
    from typing import get_args

    from coolhunter_api.domain.garment import Region
    from coolhunter_core.association import REGION_GROUP

    assert set(get_args(Region)) == set(REGION_GROUP.values())
    with pytest.raises(ValidationError):
        Garment(**{**_garment_kwargs(), "region": "torso"})
