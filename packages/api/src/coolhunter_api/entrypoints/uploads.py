"""Read an uploaded photo safely: bounded read, magic-byte sniff, header pixel check.

The upload is re-encoded to a metadata-free PNG, so EXIF (GPS, device, timestamps) and
ICC data never reach the models or the logs. The upload's file name is never read.
"""

import asyncio
import io
import warnings

from pi_heif import register_heif_opener
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.datastructures import UploadFile

from coolhunter_api.domain.photo import Photo
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge

register_heif_opener()  # lets PIL open HEIC/HEIF (iPhone photos), once at import

_HEIF_BRANDS = frozenset(
    {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
)


def _is_image(head: bytes) -> bool:
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS


def _decode(data: bytes, max_pixels: int) -> Photo:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            width, height = image.size
            if width * height > max_pixels:
                raise PhotoTooLarge
            image.load()
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.info.clear()  # ICC profile, comments and other carried-over metadata
        out = io.BytesIO()
        image.save(out, "PNG")
    except PhotoTooLarge:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        RuntimeError,  # libheif decode failures (e.g. its own image-size limit)
    ) as error:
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
    if not _is_image(data):
        raise InvalidPhoto
    return await asyncio.to_thread(_decode, data, max_pixels)


async def read_photo(file: UploadFile, max_bytes: int, max_pixels: int) -> Photo:
    data = await file.read(max_bytes + 1)
    return await decode_photo(data, max_bytes, max_pixels)
