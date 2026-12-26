"""The MediaPipe face analyser: pure numpy helpers on synthetic arrays, the analyser
with injected fake model runners, and opt-in runs of the real models."""

import asyncio
import io
import math
import os
from pathlib import Path

import numpy as np
import pytest
from coolhunter_api.domain.colour import RegionSamples
from coolhunter_api.infrastructure import mediapipe_face as mf
from coolhunter_api.infrastructure.mediapipe_face import (
    BACKGROUND,
    BODY_SKIN,
    CLOTHES,
    FACE_SKIN,
    HAIR,
    LEFT_EYE_CONTOUR,
    LEFT_EYEBROW_CONTOUR,
    LEFT_IRIS,
    RIGHT_EYE_CONTOUR,
    RIGHT_EYEBROW_CONTOUR,
    RIGHT_IRIS,
    MediaPipeFaceAnalyser,
    downscale,
    erode,
    find_paper,
    iris_ring_pixels,
    is_too_dark,
    robust_mean,
)
from coolhunter_api.platform.errors import (
    InvalidPhoto,
    NoFaceFound,
    PhotoTooLarge,
    TooDark,
)
from PIL import Image, ImageOps

REPO = Path(__file__).resolve().parents[3]
SEGMENTER = REPO / "weights" / "mediapipe" / "selfie_multiclass_256x256.tflite"
LANDMARKER = REPO / "weights" / "mediapipe" / "face_landmarker.task"
MODELS_PRESENT = SEGMENTER.is_file() and LANDMARKER.is_file()
BIG = 50_000_000

SKIN = (0.80, 0.62, 0.52)
HAIR_RGB = (0.30, 0.20, 0.12)
IRIS = (0.35, 0.45, 0.60)
GRAY = (0.50, 0.50, 0.50)
SHIRT = (0.40, 0.40, 0.60)
PAPER = (0.94, 0.94, 0.91)
BROW = (0.22, 0.16, 0.12)


def _close(actual, expected, tolerance=2 / 255):
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected, strict=True))


def _disc(shape, centre, radius):
    yy, xx = np.mgrid[: shape[0], : shape[1]]
    return (xx - centre[0]) ** 2 + (yy - centre[1]) ** 2 <= radius**2


# --- pure helpers -------------------------------------------------------------


def test_downscale_caps_the_longest_side_and_keeps_the_aspect():
    image = np.zeros((1000, 2048, 3), np.uint8)
    small = downscale(image, 1024)
    assert small.shape == (500, 1024, 3)
    assert small.dtype == np.uint8


def test_downscale_never_upscales():
    image = np.full((300, 200, 3), 7, np.uint8)
    assert downscale(image, 1024) is image


def test_erode_shrinks_a_square_by_the_radius():
    mask = np.zeros((40, 40), bool)
    mask[10:30, 10:30] = True
    eroded = erode(mask, 2)
    assert eroded.dtype == bool
    ys, xs = np.nonzero(eroded)
    assert (ys.min(), ys.max(), xs.min(), xs.max()) == (12, 27, 12, 27)


def test_erode_removes_regions_thinner_than_the_kernel():
    mask = np.zeros((40, 40), bool)
    mask[10:13, 5:35] = True
    assert not erode(mask, 2).any()


def test_erode_by_zero_is_the_mask():
    mask = np.eye(5, dtype=bool)
    assert (erode(mask, 0) == mask).all()


def test_robust_mean_trims_bright_and_dark_outliers():
    pixels = np.array([SKIN] * 90 + [(1.0, 1.0, 1.0)] * 5 + [(0.0, 0.0, 0.0)] * 5)
    assert _close(robust_mean(pixels), SKIN, 1e-6)


def test_robust_mean_is_in_range_and_rejects_no_pixels():
    assert robust_mean(np.array([(0.2, 0.4, 0.6)])) == pytest.approx((0.2, 0.4, 0.6))
    with pytest.raises(ValueError):
        robust_mean(np.empty((0, 3)))


def test_too_dark_is_judged_on_mean_luminance():
    assert is_too_dark(np.full((10, 10, 3), 0.02, np.float32))
    assert not is_too_dark(np.full((10, 10, 3), 0.5, np.float32))


def _eye(size=60, centre=(30, 30), radius=12.0):
    """Sclera, an iris ring, a black pupil and a white catchlight inside the ring."""
    image = np.ones((size, size, 3), np.float32) * 0.95
    image[_disc(image.shape, centre, radius)] = IRIS
    image[_disc(image.shape, centre, radius * 0.3)] = (0.01, 0.01, 0.01)
    image[_disc(image.shape, (centre[0] + 6, centre[1] - 4), 2.5)] = (1.0, 1.0, 1.0)
    return image


def test_ring_sampling_keeps_iris_and_drops_pupil_highlight_and_sclera():
    pixels = iris_ring_pixels(_eye(), (30.0, 30.0), 12.0)
    assert len(pixels) > 100
    assert np.allclose(pixels, IRIS, atol=1e-6)


def test_ring_sampling_respects_the_eye_opening():
    open_part = np.zeros((60, 60), bool)
    open_part[30:, :] = True  # an upper lid covering the top half
    pixels = iris_ring_pixels(_eye(), (30.0, 30.0), 12.0, open_part)
    everything = iris_ring_pixels(_eye(), (30.0, 30.0), 12.0)
    assert 0 < len(pixels) < len(everything)


def test_ring_sampling_of_a_tiny_iris_gives_nothing():
    assert len(iris_ring_pixels(_eye(), (30.0, 30.0), 1.0)) == 0


def _paper_scene():
    """A person (face, hair, body skin, a white shirt) against gray, holding paper."""
    image = np.empty((200, 300, 3), np.float32)
    image[:] = GRAY
    categories = np.full((200, 300), BACKGROUND, np.uint8)
    categories[20:110, 110:190] = FACE_SKIN
    categories[110:200, 90:210] = CLOTHES
    image[110:200, 90:210] = (0.97, 0.97, 0.97)  # white shirt
    categories[150:200, 70:90] = BODY_SKIN
    image[150:200, 70:90] = SKIN
    image[120:180, 15:60] = PAPER  # held paper, clear of every edge
    return image, categories


def test_paper_is_the_white_rectangle_not_the_white_shirt():
    image, categories = _paper_scene()
    paper = find_paper(image, categories)
    assert paper is not None
    assert _close(paper, PAPER, 1e-4)


def test_a_white_shirt_the_segmenter_missed_beside_body_skin_is_not_paper():
    image, categories = _paper_scene()
    image[120:180, 15:60] = GRAY  # no paper
    categories[110:200, 90:210] = BACKGROUND  # the shirt mislabelled background
    categories[110:200, 210:230] = BODY_SKIN  # an arm alongside it
    image[110:200, 210:230] = SKIN
    assert find_paper(image, categories) is None  # it runs off the bottom edge


def test_a_white_wall_touching_several_edges_is_not_paper():
    image = np.empty((200, 300, 3), np.float32)
    image[:] = (0.92, 0.92, 0.90)  # bright wall everywhere...
    categories = np.full((200, 300), BACKGROUND, np.uint8)
    categories[40:200, 100:200] = FACE_SKIN  # ...around the person
    image[40:200, 100:200] = SKIN
    assert find_paper(image, categories) is None


def test_small_or_coloured_bright_patches_are_not_paper():
    image = np.empty((200, 300, 3), np.float32)
    image[:] = GRAY
    categories = np.full((200, 300), BACKGROUND, np.uint8)
    image[20:24, 20:24] = PAPER  # a speck
    image[100:160, 200:260] = (0.95, 0.70, 0.30)  # bright but orange
    assert find_paper(image, categories) is None


# --- the analyser with fake model runners ------------------------------------

LANDMARK_COUNT = 478


def _landmarks(size, eyes):
    """478 normalised points: iris centre/edges and an eye contour around each eye."""
    width, height = size
    points = [(0.5, 0.5)] * LANDMARK_COUNT
    for (centre_x, centre_y), iris, contour in zip(
        eyes,
        (RIGHT_IRIS, LEFT_IRIS),
        (RIGHT_EYE_CONTOUR, LEFT_EYE_CONTOUR),
        strict=True,
    ):
        radius = 10.0
        centre, *edges = iris
        points[centre] = (centre_x / width, centre_y / height)
        for index, angle in zip(edges, (0, 90, 180, 270), strict=True):
            points[index] = (
                (centre_x + radius * math.cos(math.radians(angle))) / width,
                (centre_y + radius * math.sin(math.radians(angle))) / height,
            )
        for step, index in enumerate(contour):
            angle = 2 * math.pi * step / len(contour)
            points[index] = (
                (centre_x + 2 * radius * math.cos(angle)) / width,
                (centre_y + 1.4 * radius * math.sin(angle)) / height,
            )
    return points


EYES = ((120.0, 100.0), (180.0, 100.0))


def _selfie():
    """A 300x240 selfie as 8-bit RGB, its category map and its landmarks."""
    image = np.empty((240, 300, 3), np.float32)
    image[:] = GRAY
    categories = np.full((240, 300), BACKGROUND, np.uint8)
    categories[20:60, 80:220] = HAIR
    image[20:60, 80:220] = HAIR_RGB
    categories[60:180, 80:220] = FACE_SKIN
    image[60:180, 80:220] = SKIN
    for centre in EYES:
        image[_disc(image.shape, centre, 20)] = (0.95, 0.95, 0.95)  # sclera
        image[_disc(image.shape, centre, 10)] = IRIS
        image[_disc(image.shape, centre, 3)] = (0.01, 0.01, 0.01)
        image[_disc(image.shape, (centre[0] + 4, centre[1] - 4), 1.5)] = 1.0
    categories[180:240, 60:240] = CLOTHES
    image[180:240, 60:240] = SHIRT
    image[150:210, 10:50] = PAPER
    rgb = np.round(image * 255).astype(np.uint8)
    return rgb, categories, _landmarks((300, 240), EYES)


def _png(rgb):
    out = io.BytesIO()
    Image.fromarray(rgb).save(out, "PNG")
    return out.getvalue()


class FakeRunners:
    def __init__(self, categories, landmarks):
        self.categories = categories
        self.landmarks = landmarks
        self.seen = []

    def segment(self, image):
        self.seen.append(image.shape)
        return self.categories

    def landmark(self, image):
        self.seen.append(image.shape)
        return self.landmarks


def _analyse(data, runners):
    analyser = MediaPipeFaceAnalyser(runners.segment, runners.landmark, BIG)
    return asyncio.run(analyser.analyse(data))


def test_the_analyser_maps_model_outputs_to_region_samples():
    rgb, categories, landmarks = _selfie()
    samples = _analyse(_png(rgb), FakeRunners(categories, landmarks))

    assert isinstance(samples, RegionSamples)
    assert samples.balanced_by is None
    assert _close(samples.skin, SKIN)
    assert _close(samples.hair, HAIR_RGB)
    assert _close(samples.iris, IRIS)
    assert samples.paper is not None and _close(samples.paper, PAPER)
    expected_mean = tuple(float(c) for c in (rgb / 255).reshape(-1, 3).mean(axis=0))
    assert _close(samples.image_mean, expected_mean, 1e-4)


def test_the_models_see_the_photo_downscaled_to_1024():
    rgb, categories, landmarks = _selfie()
    big = np.asarray(Image.fromarray(rgb).resize((3000, 2400), Image.NEAREST))
    runners = FakeRunners(categories, landmarks)  # categories resized back up
    _analyse(_png(big), runners)
    assert runners.seen and all(shape == (819, 1024, 3) for shape in runners.seen)


def test_a_large_photo_is_shrunk_before_it_is_turned_upright(monkeypatch):
    turned = []
    transpose = ImageOps.exif_transpose

    def spy(image, **kwargs):
        turned.append(image.size)
        return transpose(image, **kwargs)

    monkeypatch.setattr(ImageOps, "exif_transpose", spy)
    rgb, categories, landmarks = _selfie()
    big = np.asarray(Image.fromarray(rgb).resize((3000, 2400), Image.NEAREST))

    _analyse(_png(big), FakeRunners(categories, landmarks))

    assert turned == [(1024, 819)]


def test_the_pixel_cap_is_checked_on_the_full_size():
    rgb, categories, landmarks = _selfie()
    runners = FakeRunners(categories, landmarks)
    analyser = MediaPipeFaceAnalyser(runners.segment, runners.landmark, 300 * 240 - 1)
    with pytest.raises(PhotoTooLarge):
        asyncio.run(analyser.analyse(_png(rgb)))


def test_the_paper_is_optional():
    rgb, categories, landmarks = _selfie()
    rgb[150:210, 10:50] = 128
    assert _analyse(_png(rgb), FakeRunners(categories, landmarks)).paper is None


def test_no_face_raises_no_face_found():
    rgb, categories, _ = _selfie()
    with pytest.raises(NoFaceFound):
        _analyse(_png(rgb), FakeRunners(categories, None))


def test_landmarks_without_irises_raise_no_face_found():
    rgb, categories, landmarks = _selfie()
    with pytest.raises(NoFaceFound):
        _analyse(_png(rgb), FakeRunners(categories, landmarks[:468]))


def test_too_little_face_skin_raises_no_face_found():
    rgb, categories, landmarks = _selfie()
    categories[categories == FACE_SKIN] = BACKGROUND
    categories[100:104, 100:104] = FACE_SKIN
    with pytest.raises(NoFaceFound):
        _analyse(_png(rgb), FakeRunners(categories, landmarks))


def test_the_mediapipe_eyebrow_contours_are_the_face_mesh_ones():
    # FACEMESH_RIGHT_EYEBROW / FACEMESH_LEFT_EYEBROW: upper edge outer -> inner,
    # then the lower edge inner -> outer, so the polygon closes without crossing
    assert RIGHT_EYEBROW_CONTOUR == (70, 63, 105, 66, 107, 55, 65, 52, 53, 46)
    assert LEFT_EYEBROW_CONTOUR == (300, 293, 334, 296, 336, 285, 295, 282, 283, 276)


BROW_TOP, BROW_BOTTOM, BROW_HALF_WIDTH = 66, 76, 18


def _with_brows(landmarks):
    """The eyebrow contour points as a box above each eye, in contour order."""
    points = list(landmarks)
    for (centre_x, _), contour in zip(
        EYES, (RIGHT_EYEBROW_CONTOUR, LEFT_EYEBROW_CONTOUR), strict=True
    ):
        upper, lower = contour[:5], contour[5:]
        xs = np.linspace(centre_x - BROW_HALF_WIDTH, centre_x + BROW_HALF_WIDTH, 5)
        for index, x in zip(upper, xs, strict=True):
            points[index] = (x / 300, BROW_TOP / 240)
        for index, x in zip(lower, xs[::-1], strict=True):
            points[index] = (x / 300, BROW_BOTTOM / 240)
    return points


def _bald_selfie(brows=True):
    """The selfie with a bare head (no hair) and sparse eyebrows above the eyes."""
    rgb, categories, landmarks = _selfie()
    categories[categories == HAIR] = FACE_SKIN
    rgb[20:60, 80:220] = np.round(np.array(SKIN) * 255)
    if brows:
        for centre_x, _ in EYES:
            left, right = (
                int(centre_x) - BROW_HALF_WIDTH,
                int(centre_x) + BROW_HALF_WIDTH,
            )
            rgb[BROW_TOP:BROW_BOTTOM, left:right] = np.round(np.array(BROW) * 255)
            rgb[BROW_TOP:BROW_BOTTOM, left:right:4] = np.round(np.array(SKIN) * 255)
    return rgb, categories, _with_brows(landmarks)


def test_without_hair_the_hair_colour_is_read_from_the_eyebrows():
    rgb, categories, landmarks = _bald_selfie()
    samples = _analyse(_png(rgb), FakeRunners(categories, landmarks))
    assert samples.hair_source == "eyebrows"
    assert _close(samples.hair, BROW)
    assert _close(samples.skin, SKIN)


def test_with_hair_the_eyebrows_are_not_used():
    rgb, categories, landmarks = _selfie()
    samples = _analyse(_png(rgb), FakeRunners(categories, _with_brows(landmarks)))
    assert samples.hair_source == "hair"
    assert _close(samples.hair, HAIR_RGB)


def test_no_hair_and_no_eyebrows_raises_no_face_found():
    rgb, categories, landmarks = _bald_selfie(brows=False)
    with pytest.raises(NoFaceFound, match="hair nor eyebrows"):
        _analyse(_png(rgb), FakeRunners(categories, landmarks))


def test_no_hair_and_no_eyebrow_landmarks_raises_no_face_found():
    rgb, categories, landmarks = _selfie()
    categories[categories == HAIR] = BACKGROUND
    with pytest.raises(NoFaceFound, match="hair nor eyebrows"):
        _analyse(_png(rgb), FakeRunners(categories, landmarks))


def test_irises_lost_in_glare_raise_no_face_found():
    rgb, categories, landmarks = _selfie()
    for centre in EYES:
        rgb[_disc(rgb.shape, centre, 10)] = 255
    with pytest.raises(NoFaceFound):
        _analyse(_png(rgb), FakeRunners(categories, landmarks))


def test_a_dark_photo_raises_too_dark_before_running_the_models():
    rgb, categories, landmarks = _selfie()
    runners = FakeRunners(categories, landmarks)
    with pytest.raises(TooDark):
        _analyse(_png((rgb * 0.05).astype(np.uint8)), runners)
    assert runners.seen == []


def test_dark_skin_in_a_bright_scene_raises_too_dark():
    rgb, categories, landmarks = _selfie()
    rgb[categories == FACE_SKIN] = 6
    with pytest.raises(TooDark):
        _analyse(_png(rgb), FakeRunners(categories, landmarks))


@pytest.mark.parametrize("data", [b"not an image", b"\x89PNG\r\n\x1a\n" + b"\0" * 40])
def test_undecodable_bytes_raise_invalid_photo(data):
    _, categories, landmarks = _selfie()
    with pytest.raises(InvalidPhoto):
        _analyse(data, FakeRunners(categories, landmarks))


def test_the_analyser_writes_nothing_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rgb, categories, landmarks = _selfie()
    _analyse(_png(rgb), FakeRunners(categories, landmarks))
    assert list(tmp_path.iterdir()) == []


def test_from_paths_loads_nothing_until_first_use(tmp_path):
    analyser = MediaPipeFaceAnalyser.from_paths(
        tmp_path / "missing.tflite", tmp_path / "missing.task", BIG
    )
    assert isinstance(analyser, MediaPipeFaceAnalyser)
    rgb, _, _ = _selfie()
    with pytest.raises(FileNotFoundError, match="fetch_models"):
        asyncio.run(analyser.analyse(_png(rgb)))


# --- the real models (skipped unless the files are fetched) -------------------

needs_models = pytest.mark.skipif(
    not MODELS_PRESENT, reason="run `just -f api.just fetch-models` first"
)


@needs_models
def test_the_real_models_load_and_find_no_face_in_a_synthetic_image():
    analyser = MediaPipeFaceAnalyser.from_paths(SEGMENTER, LANDMARKER, BIG)
    rng = np.random.default_rng(0)
    noise = rng.integers(60, 200, size=(480, 640, 3), dtype=np.uint8)
    with pytest.raises(NoFaceFound):
        asyncio.run(analyser.analyse(_png(noise)))


@needs_models
@pytest.mark.skipif(
    not os.environ.get("COOLHUNTER_TEST_SELFIE"),
    reason="set COOLHUNTER_TEST_SELFIE to a local, consented selfie",
)
def test_the_real_models_measure_a_consented_selfie():
    data = Path(os.environ["COOLHUNTER_TEST_SELFIE"]).read_bytes()
    analyser = MediaPipeFaceAnalyser.from_paths(SEGMENTER, LANDMARKER, BIG)
    samples = asyncio.run(analyser.analyse(data))
    assert isinstance(samples, RegionSamples)
    # skin is lighter than the iris and hair in nearly every selfie
    assert sum(samples.skin) > sum(samples.iris)
    assert sum(samples.skin) > sum(samples.hair)


def test_module_constants_are_documented_as_calls():
    assert "(call)" in (mf.__doc__ or "")
