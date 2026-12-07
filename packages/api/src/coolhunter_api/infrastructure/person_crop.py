"""The PersonCropper port: a person's box from the photo, with real background, as PNG.

A person crop shows a face and the street, so it only goes to a describer on this
machine (ADR 0006). The PNG carries no metadata: no EXIF, ICC profile or text chunk.
"""

import asyncio
import io
import math

from PIL import Image, ImageOps, UnidentifiedImageError

from coolhunter_api.domain.photo import Box, Photo
from coolhunter_api.platform.errors import InvalidPhoto

MARGIN = 0.08
MAX_LONG_SIDE = 1024
# Smaller person crops made the model invent garments in the prototype.
MIN_SHORT_SIDE = 224


def crop_bounds(
    box: Box, width: int, height: int, margin: float
) -> tuple[int, int, int, int]:
    """The box grown by `margin` of its own size on each side, clamped to the image."""
    dx = (box.x2 - box.x1) * margin
    dy = (box.y2 - box.y1) * margin
    x1 = max(0, math.floor(box.x1 - dx))
    y1 = max(0, math.floor(box.y1 - dy))
    x2 = min(width, math.ceil(box.x2 + dx))
    y2 = min(height, math.ceil(box.y2 + dy))
    if x2 <= x1 or y2 <= y1:
        raise InvalidPhoto("the person box lies outside the photo")
    return x1, y1, x2, y2


def scaled_size(
    width: int, height: int, max_long: int, min_short: int
) -> tuple[int, int]:
    """Shrink to max_long on the long side, or grow a small crop to min_short on the short side.

    The long-side cap wins: a very thin crop is grown only until its long side reaches it.
    """
    long, short = max(width, height), min(width, height)
    if long > max_long:
        scale = max_long / long
    elif short < min_short:
        scale = min(min_short / short, max_long / long)
    else:
        return width, height
    return max(1, round(width * scale)), max(1, round(height * scale))


def prepare_person_crop(
    content: bytes,
    box: Box,
    margin: float = MARGIN,
    max_long: int = MAX_LONG_SIDE,
    min_short: int = MIN_SHORT_SIDE,
) -> bytes:
    image = _decode(content)
    crop = image.crop(crop_bounds(box, image.width, image.height, margin))
    size = scaled_size(crop.width, crop.height, max_long, min_short)
    if size != crop.size:
        crop = crop.resize(size, Image.Resampling.LANCZOS)
    bare = Image.new("RGB", crop.size)
    bare.paste(crop)  # a fresh image: nothing of the source's info is carried over
    buffer = io.BytesIO()
    bare.save(buffer, format="PNG")
    return buffer.getvalue()


def _decode(content: bytes) -> Image.Image:
    # The same orientation the finder uses, so the person box lands on the same pixels.
    try:
        with Image.open(io.BytesIO(content)) as handle:
            return ImageOps.exif_transpose(handle).convert("RGB")
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ) as error:
        raise InvalidPhoto("the photo cannot be read") from error


class PillowPersonCropper:
    async def crop(self, photo: Photo, box: Box) -> bytes:
        return await asyncio.to_thread(prepare_person_crop, photo.content, box)
