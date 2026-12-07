"""Person crop preparation: margin, clamp, scaling, upscale of small crops, bare PNG."""

import asyncio
import io

import pytest
from coolhunter_api.application.ports import PersonCropper
from coolhunter_api.domain.photo import Box, Photo
from coolhunter_api.infrastructure.person_crop import (
    PillowPersonCropper,
    crop_bounds,
    prepare_person_crop,
    scaled_size,
)
from coolhunter_api.platform.errors import InvalidPhoto
from PIL import Image, PngImagePlugin


def encode(image, fmt="PNG", **kwargs):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **kwargs)
    return buffer.getvalue()


def decode(data):
    return Image.open(io.BytesIO(data))


def png_chunks(data):
    chunks, at = [], 8
    while at < len(data):
        length = int.from_bytes(data[at : at + 4], "big")
        chunks.append(data[at + 4 : at + 8].decode())
        at += 12 + length
    return chunks


def test_margin_is_eight_percent_of_the_box_on_each_side():
    box = Box(x1=100, y1=200, x2=200, y2=400)
    assert crop_bounds(box, 1000, 1000, 0.08) == (92, 184, 208, 416)


def test_margin_is_clamped_to_the_image():
    box = Box(x1=2, y1=1, x2=98, y2=99)
    assert crop_bounds(box, 100, 100, 0.08) == (0, 0, 100, 100)


def test_fractional_bounds_widen_outward():
    box = Box(x1=10.4, y1=10.4, x2=20.6, y2=20.6)
    assert crop_bounds(box, 100, 100, 0.0) == (10, 10, 21, 21)


def test_a_box_outside_the_photo_is_an_invalid_photo():
    with pytest.raises(InvalidPhoto):
        crop_bounds(Box(x1=200, y1=200, x2=300, y2=300), 100, 100, 0.08)


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((400, 800), (400, 800)),  # within both limits: unchanged
        ((1000, 2048), (500, 1024)),  # long side capped at 1024
        ((2048, 1000), (1024, 500)),
        ((77, 82), (224, 239)),  # short side under 224: upscaled to 224
        ((100, 300), (224, 672)),
        ((224, 224), (224, 224)),
        ((100, 2000), (51, 1024)),  # the long-side cap wins over the upscale
        ((150, 900), (171, 1024)),  # upscaled only as far as the cap allows
    ],
)
def test_scaled_size(size, expected):
    assert scaled_size(*size, max_long=1024, min_short=224) == expected


def test_prepare_keeps_the_real_background_inside_the_box():
    image = Image.new("RGB", (400, 400), (0, 0, 255))
    image.paste((255, 0, 0), (100, 100, 300, 300))
    out = decode(
        prepare_person_crop(encode(image), Box(x1=100, y1=100, x2=300, y2=300))
    )
    # 200 px box + 16 px margin each side = 232, between the limits: no scaling
    assert out.size == (232, 232)
    assert out.getpixel((116, 116)) == (255, 0, 0)
    assert out.getpixel((2, 2)) == (0, 0, 255)  # the margin is real background


def test_prepare_upscales_a_small_person():
    image = Image.new("RGB", (500, 400), (10, 20, 30))
    out = decode(
        prepare_person_crop(encode(image), Box(x1=200, y1=150, x2=250, y2=250))
    )
    assert min(out.size) == 224


def test_prepare_downscales_a_large_person():
    image = Image.new("RGB", (1500, 3000), (10, 20, 30))
    out = decode(prepare_person_crop(encode(image), Box(x1=0, y1=0, x2=1500, y2=3000)))
    assert max(out.size) == 1024


def test_prepare_outputs_a_png_with_no_metadata():
    image = Image.new("RGB", (300, 300), (10, 20, 30))
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "taken at home")
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    source = encode(
        image, pnginfo=info, exif=exif, icc_profile=b"fake-icc", dpi=(72, 72)
    )
    assert {"tEXt", "eXIf", "iCCP", "pHYs"} <= set(png_chunks(source))

    out = prepare_person_crop(source, Box(x1=10, y1=10, x2=290, y2=290))
    assert out.startswith(b"\x89PNG\r\n\x1a\n")
    assert set(png_chunks(out)) == {"IHDR", "IDAT", "IEND"}
    assert b"taken at home" not in out
    assert b"PhoneMaker" not in out


def test_prepare_reads_a_jpeg_with_exif_and_drops_it():
    image = Image.new("RGB", (300, 300), (200, 20, 30))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    out = prepare_person_crop(
        encode(image, "JPEG", exif=exif), Box(x1=10, y1=10, x2=290, y2=290)
    )
    assert set(png_chunks(out)) == {"IHDR", "IDAT", "IEND"}


def test_prepare_rejects_bytes_that_are_not_an_image():
    with pytest.raises(InvalidPhoto):
        prepare_person_crop(b"not an image", Box(x1=0, y1=0, x2=10, y2=10))


def test_the_cropper_implements_the_port_and_crops_the_photo():
    image = Image.new("RGB", (300, 300), (10, 20, 30))
    content = encode(image)
    photo = Photo(content=content, media_type="image/png", width=300, height=300)
    box = Box(x1=50, y1=50, x2=250, y2=250)
    cropper = PillowPersonCropper()
    assert isinstance(cropper, PersonCropper)
    assert asyncio.run(cropper.crop(photo, box)) == prepare_person_crop(content, box)
