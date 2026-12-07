import asyncio
import io
from pathlib import Path

import pytest
from coolhunter_api.entrypoints.uploads import decode_photo, read_photo
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge
from PIL import Image
from starlette.datastructures import UploadFile

BIG = 10_000_000


def _upload(data: bytes) -> UploadFile:
    return UploadFile(io.BytesIO(data), filename="private-name.jpg")


def _image(fmt="PNG", size=(40, 20), **save):
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buffer, fmt, **save)
    return buffer.getvalue()


def _read(data, max_bytes=BIG, max_pixels=BIG):
    return asyncio.run(read_photo(_upload(data), max_bytes, max_pixels))


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_formats_are_reencoded_to_png(fmt):
    photo = _read(_image(fmt))

    assert photo.media_type == "image/png"
    assert photo.content.startswith(b"\x89PNG")
    assert (photo.width, photo.height) == (40, 20)


def test_gif_is_invalid():
    with pytest.raises(InvalidPhoto):
        _read(_image("GIF"))


def test_text_is_invalid():
    with pytest.raises(InvalidPhoto):
        _read(b"not an image at all")


def test_empty_is_invalid():
    with pytest.raises(InvalidPhoto):
        _read(b"")


def test_truncated_jpeg_is_invalid():
    with pytest.raises(InvalidPhoto):
        _read(_image("JPEG", size=(300, 300))[:300])


def test_exactly_max_bytes_is_accepted_and_one_more_is_not():
    data = _image()
    assert _read(data, max_bytes=len(data)).width == 40
    with pytest.raises(PhotoTooLarge):
        _read(data, max_bytes=len(data) - 1)


def test_reads_at_most_one_byte_beyond_the_limit():
    class Counting(io.BytesIO):
        asked = 0

        def read(self, size=-1):
            Counting.asked = size
            return super().read(size)

    with pytest.raises(PhotoTooLarge):
        asyncio.run(read_photo(UploadFile(Counting(_image())), 10, BIG))
    assert Counting.asked == 11


def test_pixel_limit_uses_the_header():
    with pytest.raises(PhotoTooLarge):
        _read(_image(size=(100, 100)), max_pixels=9_999)
    assert _read(_image(size=(100, 100)), max_pixels=10_000).width == 100


def test_exif_orientation_is_applied():
    image = Image.new("RGB", (40, 20), (1, 2, 3))
    exif = Image.Exif()
    exif[0x0112] = 6
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)

    photo = _read(buffer.getvalue())

    assert (photo.width, photo.height) == (20, 40)
    assert Image.open(io.BytesIO(photo.content)).size == (20, 40)


def test_metadata_is_dropped():
    image = Image.new("RGB", (40, 20))
    exif = Image.Exif()
    exif[0x010F] = "Camera Maker"
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif, icc_profile=b"icc")

    photo = _read(buffer.getvalue())

    out = Image.open(io.BytesIO(photo.content))
    assert not out.getexif()
    assert out.info == {}
    assert b"Camera Maker" not in photo.content
    assert b"eXIf" not in photo.content and b"tEXt" not in photo.content


def test_decode_photo_checks_size_type_and_pixels():
    from coolhunter_api.entrypoints.uploads import decode_photo

    photo = asyncio.run(decode_photo(_image(), BIG, BIG))
    assert photo.media_type == "image/png"
    with pytest.raises(PhotoTooLarge):
        asyncio.run(decode_photo(_image(), 10, BIG))
    with pytest.raises(InvalidPhoto):
        asyncio.run(decode_photo(b"not an image at all", BIG, BIG))
    with pytest.raises(PhotoTooLarge):
        asyncio.run(decode_photo(_image(), BIG, 10))


# Synthetic solid-colour 64x48 HEIC files, generated once with pillow-heif (pi-heif
# only decodes). The second carries EXIF orientation 6 (rotate 90 degrees).
HEIC = (Path(__file__).parent / "fixtures" / "plain.heic").read_bytes()
HEIC_ROTATED = (Path(__file__).parent / "fixtures" / "rot6.heic").read_bytes()


def test_heic_is_reencoded_to_png():
    photo = _read(HEIC)

    assert photo.media_type == "image/png"
    assert photo.content.startswith(b"\x89PNG")
    assert (photo.width, photo.height) == (64, 48)
    sent = Image.open(io.BytesIO(photo.content))
    assert sent.info == {}
    assert not sent.getexif()


def test_heic_goes_through_decode_photo_too():
    photo = asyncio.run(decode_photo(HEIC, BIG, BIG))

    assert (photo.width, photo.height) == (64, 48)


def test_heic_exif_orientation_is_applied():
    photo = _read(HEIC_ROTATED)

    assert (photo.width, photo.height) == (48, 64)


def test_heic_over_the_pixel_limit_is_too_large():
    with pytest.raises(PhotoTooLarge):
        _read(HEIC, max_pixels=64 * 48 - 1)


def test_heic_pixels_are_not_loaded_when_over_the_limit(monkeypatch):
    def boom(self, *args, **kwargs):
        raise AssertionError("pixels were loaded")

    monkeypatch.setattr(Image.Image, "load", boom)
    with pytest.raises(PhotoTooLarge):
        _read(HEIC, max_pixels=10)


@pytest.mark.parametrize("keep", [12, 40, 200])
def test_truncated_heic_is_invalid(keep):
    with pytest.raises(InvalidPhoto):
        _read(HEIC[:keep])


def test_heic_brand_with_garbage_body_is_invalid():
    with pytest.raises(InvalidPhoto):
        _read(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64)


@pytest.mark.parametrize("brand", [b"avif", b"mp42", b"qt  "])
def test_other_iso_bmff_brands_are_invalid(brand):
    with pytest.raises(InvalidPhoto):
        _read(b"\x00\x00\x00\x18ftyp" + brand + b"\x00" * 64)


def test_heif_decoder_runtime_error_is_invalid(monkeypatch):
    def fail(self, *args, **kwargs):
        raise RuntimeError("Memory allocation error: Security limit exceeded")

    monkeypatch.setattr(Image.Image, "load", fail)
    with pytest.raises(InvalidPhoto):
        _read(HEIC)
