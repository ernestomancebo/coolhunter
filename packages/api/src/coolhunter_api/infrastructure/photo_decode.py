"""Open an uploaded image safely: magic-byte sniff, header pixel check, EXIF orientation.

Shared by the upload path (entrypoints/uploads.py re-encodes the result to PNG) and
the face analyser (which reads the pixels). HEIC/HEIF (iPhone photos) open too.
The returned image carries no metadata: EXIF, ICC and comments are dropped.
"""

import io
import warnings

from pi_heif import register_heif_opener
from PIL import Image, ImageOps, UnidentifiedImageError

from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge

register_heif_opener()  # lets PIL open HEIC/HEIF (iPhone photos), once at import

_HEIF_BRANDS = frozenset(
    {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
)


def is_image(head: bytes) -> bool:
    """True when the bytes start like a JPEG, PNG, WebP or HEIC/HEIF file."""
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS


def open_rgb(data: bytes, max_pixels: int, max_side: int | None = None) -> Image.Image:
    """Decode to an upright RGB image with no metadata.

    With max_side, the image is shrunk (never enlarged) until its longest side is
    at most that, before any full-size copy is made; a JPEG is already decoded at
    a reduced scale.

    Raises PhotoTooLarge past max_pixels (checked from the header, before decoding)
    and InvalidPhoto for anything that does not decode.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            width, height = image.size
            if width * height > max_pixels:
                raise PhotoTooLarge
            size = None
            if max_side is not None and max(width, height) > max_side:
                scale = max_side / max(width, height)
                size = (max(1, round(width * scale)), max(1, round(height * scale)))
                image.draft("RGB", size)  # JPEG only; never smaller than size
            image.load()
        if size is not None:
            # rebinding frees the larger image. Convert first: a palette image
            # would otherwise be resized by dropping pixels.
            if image.mode != "RGB":
                image = image.convert("RGB")
            image = image.resize(size, Image.Resampling.BOX)  # area average
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.info.clear()  # ICC profile, comments and other carried-over metadata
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
    return image
