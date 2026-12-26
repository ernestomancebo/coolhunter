"""The garment cutter, the person check and the garment colours, on synthetic
arrays with fake model runners: no weights needed."""

import asyncio
import io
import threading
import time

import numpy as np
import pytest
from coolhunter_api.application.ports import CutGarment, GarmentCutter, NeedsRetake
from coolhunter_api.domain.closet import COLOURS, GarmentColour, lab_of
from coolhunter_api.infrastructure.garment_colours import garment_colours
from coolhunter_api.infrastructure.garment_cutout import LazyU2Netp, OnnxGarmentCutter
from coolhunter_api.infrastructure.mediapipe_face import BODY_SKIN, FACE_SKIN
from coolhunter_api.infrastructure.person_check import BODY_SKIN_MAX, FACE_SKIN_MAX
from coolhunter_api.infrastructure.photo_decode import open_rgb
from coolhunter_api.platform.errors import PhotoTooLarge
from PIL import Image, ImageOps

BIG = 50_000_000
BACKGROUND_RGB = (0, 255, 0)


def _rgb(name):
    return tuple(bytes.fromhex(COLOURS[name][1:]))


def _scene(colour="red", size=(200, 200)):
    """A garment square in the middle of a pure green background."""
    height, width = size
    image = np.empty((height, width, 3), np.uint8)
    image[:] = BACKGROUND_RGB
    image[height // 4 : 3 * height // 4, width // 4 : 3 * width // 4] = _rgb(colour)
    return image


def _square(image):
    height, width = image.shape[:2]
    mask = np.zeros((height, width), bool)
    mask[height // 4 : 3 * height // 4, width // 4 : 3 * width // 4] = True
    return mask


def _png(rgb):
    out = io.BytesIO()
    Image.fromarray(rgb).save(out, "PNG")
    return out.getvalue()


def _no_face(image):
    return None


def _a_face(image):
    return [(0.5, 0.5)]


def _skin(category, share):
    def segment(image):
        categories = np.zeros(image.shape[:2], np.uint8)
        categories.flat[: round(share * categories.size)] = category
        return categories

    return segment


_no_skin = _skin(BODY_SKIN, 0.0)


def _cut(
    photo,
    *,
    segment=_no_skin,
    landmark=_no_face,
    mask=_square,
    max_pixels=BIG,
    allow_print=False,
) -> CutGarment:
    cutter = OnnxGarmentCutter(segment, landmark, mask, max_pixels)
    return asyncio.run(cutter.cut(photo, allow_print=allow_print))


def _refused(photo, **kwargs) -> NeedsRetake:
    with pytest.raises(NeedsRetake) as refused:
        _cut(photo, **kwargs)
    return refused.value


def _open(data):
    return Image.open(io.BytesIO(data))


# --- the person check ---------------------------------------------------------


def test_a_face_needs_a_retake():
    refused = _refused(_png(_scene()), landmark=_a_face)
    assert refused.reason == "person"
    assert refused.status == 422
    assert refused.slug == "needs-retake"
    assert refused.detail == ""


def test_bare_skin_without_a_face_needs_a_retake():
    assert _refused(_png(_scene()), segment=_skin(BODY_SKIN, 0.10)).reason == "person"


def test_face_skin_without_landmarks_needs_a_retake():
    assert _refused(_png(_scene()), segment=_skin(FACE_SKIN, 0.05)).reason == "person"


def test_a_small_hand_is_allowed():
    assert _cut(_png(_scene()), segment=_skin(BODY_SKIN, 0.03)).colors


def test_the_skin_limits():
    assert (FACE_SKIN_MAX, BODY_SKIN_MAX) == (0.02, 0.08)


def test_allow_print_skips_the_person_check():
    def never(image):
        raise AssertionError("the person check ran")

    cut = _cut(_png(_scene()), segment=never, landmark=never, allow_print=True)
    assert cut.colors


# --- the mask and the photo ---------------------------------------------------


@pytest.mark.parametrize("share", [0.04, 0.96])
def test_mask_outside_5_to_95_percent(share):
    def mask(image):
        out = np.zeros(image.shape[:2], bool)
        out[:, : round(share * image.shape[1])] = True
        return out

    assert _refused(_png(_scene()), mask=mask).reason == "too_alike"


@pytest.mark.parametrize(
    ("photo", "max_pixels"),
    [
        (b"not an image", BIG),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 40, BIG),
        (_png(_scene()), 200 * 200 - 1),
    ],
    ids=["not an image", "broken", "too many pixels"],
)
def test_unreadable_and_oversized_photos(photo, max_pixels):
    refused = _refused(photo, max_pixels=max_pixels)
    assert refused.reason == "unreadable"
    assert refused.__context__ is None or refused.__suppress_context__


def test_the_models_see_the_photo_shrunk_to_1024():
    seen = []

    def mask(image):
        seen.append(image.shape)
        return _square(image)

    cut = _cut(_png(_scene(size=(1500, 3000))), mask=mask)
    assert seen == [(512, 1024, 3)]
    assert _open(cut.picture).size == (768, 384)
    assert _open(cut.on_grey).size == (1024, 512)


def test_a_small_photo_is_not_enlarged():
    cut = _cut(_png(_scene()))
    assert _open(cut.picture).size == (200, 200)


def _marked(format, orientation):
    """A 3000x2000 grey photo with a red top-left corner, as stored."""
    image = Image.new("RGB", (3000, 2000), (128, 128, 128))
    image.paste((255, 0, 0), (0, 0, 600, 600))
    exif = Image.Exif()
    exif[0x0112] = orientation
    out = io.BytesIO()
    image.save(out, format, exif=exif)
    return out.getvalue()


@pytest.mark.parametrize("format", ["JPEG", "PNG", "WEBP"])
def test_a_large_photo_is_shrunk_before_it_is_turned_upright(format, monkeypatch):
    turned = []
    transpose = ImageOps.exif_transpose

    def spy(image, **kwargs):
        turned.append(image.size)
        return transpose(image, **kwargs)

    monkeypatch.setattr(ImageOps, "exif_transpose", spy)

    image = open_rgb(_marked(format, 6), BIG, max_side=1024)

    assert turned == [(1024, 683)]
    assert image.size == (683, 1024)
    assert image.mode == "RGB" and not image.info
    # orientation 6 turns a quarter clockwise: the top-left corner goes top-right
    red, green, _ = image.getpixel((683 - 50, 50))
    assert red > 230 and green < 30
    assert abs(image.getpixel((50, 50))[1] - 128) <= 3


def test_a_large_jpeg_is_decoded_at_reduced_scale(monkeypatch):
    from PIL.JpegImagePlugin import JpegImageFile

    decoded = []
    load = JpegImageFile.load

    def spy(image):
        decoded.append(image.size)
        return load(image)

    monkeypatch.setattr(JpegImageFile, "load", spy)
    open_rgb(_marked("JPEG", 1), BIG, max_side=1024)

    assert decoded and set(decoded) == {(1500, 1000)}


def test_the_pixel_cap_is_checked_on_the_full_size():
    with pytest.raises(PhotoTooLarge):
        open_rgb(_marked("JPEG", 1), 3000 * 2000 - 1, max_side=1024)


def test_a_palette_photo_is_averaged_not_thinned():
    checks = np.indices((2048, 2048)).sum(axis=0) % 2 * 255
    out = io.BytesIO()
    Image.fromarray(checks.astype(np.uint8)).convert("P").save(out, "PNG")
    image = open_rgb(out.getvalue(), BIG, max_side=1024)
    assert abs(image.getpixel((500, 500))[0] - 128) <= 2


# --- the pictures -------------------------------------------------------------


def test_the_pictures_are_webp_with_alpha_and_jpeg():
    cut = _cut(_png(_scene()))
    picture, on_grey = _open(cut.picture), _open(cut.on_grey)
    assert (picture.format, picture.mode) == ("WEBP", "RGBA")
    assert (on_grey.format, on_grey.mode) == ("JPEG", "RGB")
    assert picture.getpixel((100, 100))[3] == 255
    assert picture.getpixel((5, 5))[3] == 0


def test_outputs_carry_no_metadata():
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    exif.get_ifd(0x8825)[2] = (18.0, 28.0, 0.0)
    out = io.BytesIO()
    Image.fromarray(_scene()).save(
        out, "JPEG", exif=exif, icc_profile=b"secret-profile", comment=b"secret note"
    )
    source = out.getvalue()
    assert b"SecretCamera" in source

    cut = _cut(source)
    for data in (cut.picture, cut.on_grey):
        image = _open(data)
        assert not image.getexif()
        assert not {"exif", "icc_profile", "comment", "xmp"} & set(image.info)
        for secret in (b"SecretCamera", b"secret-profile", b"secret note", b"Exif"):
            assert secret not in data


def test_background_is_absent_from_the_grey_picture():
    cut = _cut(_png(_scene()))
    on_grey = np.asarray(_open(cut.on_grey).convert("RGB"), int)
    assert np.abs(on_grey[5, 5] - 128).max() <= 2
    assert np.abs(on_grey[100, 100] - _rgb("red")).max() <= 6
    greenness = on_grey[..., 1] - np.maximum(on_grey[..., 0], on_grey[..., 2])
    assert greenness.max() < 40


def test_the_background_is_not_hidden_under_the_transparency():
    cut = _cut(_png(_scene(size=(1500, 1500))))
    pixels = np.asarray(_open(cut.picture).convert("RGBA"), int)
    greenness = pixels[..., 1] - np.maximum(pixels[..., 0], pixels[..., 2])
    assert greenness.max() < 40


def test_a_garment_is_printed_in_no_representation():
    cut = _cut(_png(_scene()))
    assert "red" not in repr(cut) and "\\x" not in repr(cut)


# --- the colours --------------------------------------------------------------


def _columns(*parts):
    """A 100x100 image of vertical bands, given as (colour name, width) pairs."""
    row = [_rgb(name) for name, width in parts for _ in range(width)]
    return np.array([row] * 100, np.uint8)


def test_colours_drop_shares_under_a_tenth_and_keep_three():
    image = _columns(("red", 55), ("blue", 37), ("yellow", 8))
    colours = garment_colours(image, np.ones((100, 100), bool))
    assert [c.name for c in colours] == ["red", "blue"]
    assert [c.share for c in colours] == pytest.approx([0.55, 0.37])

    image = _columns(("red", 40), ("blue", 25), ("yellow", 20), ("green", 15))
    colours = garment_colours(image, np.ones((100, 100), bool))
    assert [c.name for c in colours] == ["red", "blue", "yellow"]
    assert all(isinstance(c, GarmentColour) for c in colours)


def test_a_colour_is_reported_as_its_measured_lab():
    image = _columns(("red", 100))
    (colour,) = garment_colours(image, np.ones((100, 100), bool))
    assert colour.share == 1.0
    assert colour.lab == pytest.approx(lab_of(COLOURS["red"]), abs=1.0)


def test_the_colours_come_from_the_eroded_mask():
    image = _columns(("red", 100))
    image[20:80, 20:80] = _rgb("blue")
    image[21:79, 21:79] = _rgb("red")  # a one pixel blue rim at the mask's edge
    mask = np.zeros((100, 100), bool)
    mask[20:80, 20:80] = True
    assert [c.name for c in garment_colours(image, mask)] == ["red"]


def test_a_mask_too_thin_to_erode_still_has_colours():
    mask = np.zeros((100, 100), bool)
    mask[:, 50] = True
    assert [c.name for c in garment_colours(_columns(("red", 100)), mask)] == ["red"]


def test_a_large_garment_is_sampled_the_same_way_every_time():
    rng = np.random.default_rng(1)
    image = rng.integers(0, 256, size=(300, 300, 3), dtype=np.uint8)
    mask = np.ones((300, 300), bool)
    assert garment_colours(image, mask) == garment_colours(image, mask)


def test_even_stripes_give_the_same_main_colour_twice():
    image = np.empty((200, 200, 3), np.uint8)
    for x in range(200):
        image[:, x] = _rgb("red" if (x // 10) % 2 == 0 else "blue")
    photo = _png(image)
    first, second = _cut(photo), _cut(photo)
    assert first.colors[0].name == second.colors[0].name
    assert first.colors == second.colors
    assert {c.name for c in first.colors} == {"red", "blue"}


# --- one at a time, and the model ---------------------------------------------


def test_one_photo_is_cut_at_a_time():
    running, most = 0, 0
    lock = threading.Lock()

    def mask(image):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return _square(image)

    cutter = OnnxGarmentCutter(_no_skin, _no_face, mask, BIG)
    photo = _png(_scene())

    async def run():
        await asyncio.gather(*(cutter.cut(photo, allow_print=False) for _ in range(3)))

    asyncio.run(run())
    assert most == 1


def test_a_cancelled_cut_keeps_its_turn_until_its_thread_ends():
    running, most, calls = 0, 0, 0
    lock = threading.Lock()
    entered, release = threading.Event(), threading.Event()

    def mask(image):
        nonlocal running, most, calls
        with lock:
            running += 1
            calls += 1
            most = max(most, running)
        entered.set()
        release.wait(5)
        with lock:
            running -= 1
        return _square(image)

    cutter = OnnxGarmentCutter(_no_skin, _no_face, mask, BIG)
    photo = _png(_scene())

    async def run():
        first = asyncio.create_task(cutter.cut(photo, allow_print=False))
        assert await asyncio.to_thread(entered.wait, 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(cutter.cut(photo, allow_print=False))
        await asyncio.sleep(0.3)  # time for the second to reach the mask, if it can
        release.set()
        await second

    asyncio.run(run())
    assert (calls, most) == (2, 1)


def test_the_session_is_made_once_on_first_use_with_the_given_threads(
    tmp_path, monkeypatch
):
    import onnxruntime

    made = []

    class FakeSession:
        def __init__(self, path, options, providers):
            spinning = options.get_session_config_entry(
                "session.intra_op.allow_spinning"
            )
            made.append((path, options.intra_op_num_threads, spinning, providers))

        def get_inputs(self):
            return [type("Input", (), {"name": "image"})]

        def run(self, outputs, feed):
            x = feed["image"]
            assert x.shape == (1, 3, 320, 320) and x.dtype == np.float32
            y = np.full((1, 1, 320, 320), 2.0, np.float32)
            y[..., :160] = 7.0  # the left half, before min-max normalisation
            return [y]

    monkeypatch.setattr(onnxruntime, "InferenceSession", FakeSession)
    weights = tmp_path / "u2netp.onnx"
    weights.write_bytes(b"model")
    mask = LazyU2Netp(weights, threads=2)
    assert made == []

    image = np.full((100, 200, 3), 90, np.uint8)
    first, second = mask(image), mask(image)

    assert made == [(str(weights), 2, "0", ["CPUExecutionProvider"])]
    assert first.dtype == bool and first.shape == (100, 200)
    assert first[:, :99].all() and not first[:, 101:].any()
    assert (first == second).all()


def test_from_paths_loads_nothing_until_first_use(tmp_path):
    cutter = OnnxGarmentCutter(
        _no_skin, _no_face, LazyU2Netp(tmp_path / "missing.onnx"), BIG
    )
    with pytest.raises(FileNotFoundError, match="fetch_models"):
        asyncio.run(cutter.cut(_png(_scene()), allow_print=False))


def test_the_container_shares_the_mediapipe_tasks(clean_env):
    from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
    from coolhunter_api.platform.settings import Settings

    adapters = ShopperAdaptersContainer(settings=Settings(_env_file=None))
    analyser, cutter = adapters.face_analyser(), adapters.garment_cutter()

    assert cutter is adapters.garment_cutter()
    assert analyser._segment is cutter._segment is adapters.segmenter()
    assert analyser._landmark is cutter._landmark is adapters.landmarker()


# --- the fake -----------------------------------------------------------------


def test_the_fake_cutter_is_scripted_per_photo():
    from coolhunter_api.testing import FAKE_CUT_GARMENT, FakeGarmentCutter

    other = FAKE_CUT_GARMENT.model_copy(update={"colors": ()})
    fake: GarmentCutter = FakeGarmentCutter(
        {b"other": other, b"person": NeedsRetake("person")}
    )

    async def run():
        assert await fake.cut(b"any", allow_print=False) == FAKE_CUT_GARMENT
        assert await fake.cut(b"other", allow_print=True) == other
        with pytest.raises(NeedsRetake):
            await fake.cut(b"person", allow_print=False)

    asyncio.run(run())
    assert fake.calls == [(b"any", False), (b"other", True), (b"person", False)]
    assert lab_of(COLOURS["navy"]) == FAKE_CUT_GARMENT.colors[0].lab
