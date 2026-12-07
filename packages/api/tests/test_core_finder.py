"""CoreGarmentFinder: the core outfit finder behind the GarmentFinder port, run on in-memory fakes."""

import asyncio
import io
import threading
import time

import pytest
from coolhunter_api.domain.garment import Garment, Piece
from coolhunter_api.domain.photo import Photo
from coolhunter_api.infrastructure.core_finder import CoreGarmentFinder
from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import InvalidPhoto, SearchFailed
from coolhunter_core.testing import (
    BoxSegmenter,
    FakePersonModel,
    rect_masks,
)
from PIL import Image

SHAPE = (200, 200)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def photo_of(image: Image.Image, fmt: str = "PNG", **options) -> Photo:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **options)
    return Photo(
        content=buffer.getvalue(),
        media_type=f"image/{fmt.lower()}",
        width=image.width,
        height=image.height,
    )


def finder_for(detections, people=None, shape=SHAPE):
    people = (
        [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)] if people is None else people
    )
    masks = rect_masks(
        shape, [(int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2, _ in people]
    )
    person_model = FakePersonModel(people, shape, masks)
    finder = CoreGarmentFinder(BoxSegmenter(detections, shape), person_model, "v-test")
    return finder, person_model


TWO_PEOPLE = [
    (0, 0.9, (40, 100, 10, 90)),
    (0, 0.8, (40, 100, 110, 190)),
    (1, 0.7, (120, 190, 20, 80)),
    (4, 0.6, (120, 190, 120, 180)),
]


def grey_photo() -> Photo:
    return photo_of(Image.new("RGB", SHAPE, (128, 128, 128)))


def test_find_maps_people_and_garments():
    finder, _ = finder_for(TWO_PEOPLE)
    found = asyncio.run(finder.find(grey_photo()))
    assert finder.version == "v-test"
    assert [p.index for p in found.people] == [0, 1]
    assert found.people[0].box.x2 == 100.0
    assert len(found.garments) == 4
    first = found.garments[0].garment
    assert isinstance(first, Garment)
    assert first.class_name == "top"
    assert first.region == "upper"
    assert first.association.status == "assigned"
    assert first.association.person == 0
    assert (first.box.x1, first.box.y1, first.box.x2, first.box.y2) == (10, 40, 90, 100)
    assert first.crop_ref is None
    assert first.crop_hash is None
    assert first.polygon
    xs = [x for x, _ in first.polygon]
    ys = [y for _, y in first.polygon]
    assert (min(xs), min(ys)) == (10.0, 40.0)
    assert (max(xs), max(ys)) == (89.0, 99.0)
    assert all(isinstance(v, float) for point in first.polygon for v in point)


def test_crop_is_png_bytes_and_masked_style():
    finder, _ = finder_for([(0, 0.9, (40, 100, 10, 90))])
    image = Image.new("RGB", SHAPE, (0, 0, 200))
    found = asyncio.run(finder.find(photo_of(image)))
    crop = found.garments[0].crop
    assert crop is not None
    assert crop.startswith(PNG_MAGIC)
    decoded = Image.open(io.BytesIO(crop)).convert("RGB")
    # masked style: pixels outside the mask are filled grey, the garment keeps its colour
    assert decoded.getpixel((0, 0)) == (128, 128, 128)
    assert (0, 0, 200) in {
        decoded.getpixel((x, y))
        for x in range(decoded.width)
        for y in range(decoded.height)
    }


def test_unusable_mask_gives_crop_none():
    finder, _ = finder_for([(0, 0.9, (40, 100, 10, 90)), (1, 0.8, (120, 125, 20, 25))])
    found = asyncio.run(finder.find(grey_photo()))
    top, tiny = found.garments
    assert top.crop is not None
    assert tiny.crop is None
    assert tiny.garment.polygon


def test_exif_orientation_is_applied():
    landscape = Image.new("RGB", (200, 100), (10, 20, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to show upright
    photo = photo_of(landscape, "JPEG", exif=exif)
    finder, person_model = finder_for(
        [(0, 0.9, (40, 100, 10, 90))], people=[(0, 0, 100, 200, 0.9)], shape=(200, 100)
    )
    asyncio.run(finder.find(photo))
    seen = person_model.calls[0][0]
    assert seen.size == (100, 200)
    assert seen.mode == "RGB"


def test_garbage_bytes_raise_invalid_photo():
    finder, _ = finder_for([])
    junk = Photo(content=b"not an image", media_type="image/png", width=1, height=1)
    with pytest.raises(InvalidPhoto):
        asyncio.run(finder.find(junk))


def test_paired_garment_keeps_instance_count_in_reason_or_is_one_garment():
    pair = [(4, 0.9, (150, 190, 20, 60)), (4, 0.8, (150, 190, 120, 160))]
    finder, _ = finder_for(pair, people=[(0, 0, 200, 200, 0.9)])
    found = asyncio.run(finder.find(grey_photo()))
    shoes = [g for g in found.garments if g.garment.class_name == "footwear"]
    assert len(shoes) == 1
    assert shoes[0].garment.association.status == "assigned"


def test_piece_ids_extend_the_split_parent():
    wide = [(0, 0.9, (40, 100, 10, 190))]
    finder, _ = finder_for(wide)
    found = asyncio.run(finder.find(grey_photo()))
    pieces = [g.garment for g in found.garments if isinstance(g.garment, Piece)]
    assert len(pieces) == 2
    assert all(p.id.startswith(p.split_from + "-s") for p in pieces)


def test_error_translation_hides_details():
    error = ValueError("GET https://serpapi.com/search?api_key=SECRET failed")
    translated = to_upstream(error, SearchFailed)
    assert isinstance(translated, SearchFailed)
    assert translated.detail == ""
    assert "SECRET" not in str(translated)
    assert "serpapi" not in repr(translated.args)


class OverlapProbe:
    """A stand-in OutfitFinder that records how many `find` calls run at once."""

    def __init__(self):
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    def find(self, image):
        with self._guard:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(0.05)
        with self._guard:
            self.active -= 1
        return {"notes": [], "garments": [], "people": []}


def test_concurrent_photos_queue_instead_of_overlapping():
    finder, _ = finder_for(TWO_PEOPLE)
    probe = OverlapProbe()
    finder._finder = probe

    async def run():
        await asyncio.gather(*(finder.find(grey_photo()) for _ in range(4)))

    asyncio.run(run())
    assert probe.max_active == 1
