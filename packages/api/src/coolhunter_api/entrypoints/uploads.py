"""Read an uploaded photo safely: bounded read, magic-byte sniff, header pixel check.

The upload is re-encoded to a metadata-free PNG, so EXIF (GPS, device, timestamps) and
ICC data never reach the models or the logs. The upload's file name is never read.
"""

import asyncio
import io

from starlette.datastructures import UploadFile

from coolhunter_api.domain.photo import Photo
from coolhunter_api.infrastructure.photo_decode import is_image, open_rgb
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge


def _decode(data: bytes, max_pixels: int) -> Photo:
    image = open_rgb(data, max_pixels)
    out = io.BytesIO()
    try:
        image.save(out, "PNG")
    except (OSError, ValueError) as error:
        raise InvalidPhoto from error
    return Photo(
        content=out.getvalue(),
        media_type="image/png",
        width=image.width,
        height=image.height,
    )


async def decode_photo(data: bytes, max_bytes: int, max_pixels: int) -> Photo:
    if len(data) > max_bytes:
        raise PhotoTooLarge
    if not is_image(data):
        raise InvalidPhoto
    return await asyncio.to_thread(_decode, data, max_pixels)


async def read_photo(file: UploadFile, max_bytes: int, max_pixels: int) -> Photo:
    data = await file.read(max_bytes + 1)
    return await decode_photo(data, max_bytes, max_pixels)
