"""The Colour study's FaceAnalyser: MediaPipe on the container's CPU, nothing kept.

    bytes -> open_rgb (EXIF upright, HEIC, shrunk to MAX_SIDE) -> too dark?
          -> face landmarker (478 points, irises 468-477) + selfie multiclass segmenter
          -> per-region robust sRGB means -> RegionSamples

The image lives only in memory for the call: no bytes are logged or written.
Both models load on first use (thread-safe) and every call runs in a worker thread,
one at a time: the PhotoLimit is shared with the garment cutter.

Regions, from the segmenter's categories (0 background, 1 hair, 2 body skin,
3 face skin, 4 clothes, 5 others) and the landmarks:

- skin: face-skin pixels, eroded so edges (hairline, jaw, shadowed borders) drop
  out, minus the eye openings.
- hair: hair pixels, eroded the same way. When too little hair shows (bald, a
  hat, covered), the eyebrows stand in: each eyebrow's landmark contour is
  filled, pixels that look like face skin (luminance at least
  BROW_MAX_SKIN_LUMA of the skin's) are dropped, and of the rest only the
  darkest BROW_DARK_FRACTION is kept, since a brow is sparse hairs over skin.
  hair_source then says "eyebrows". With neither hair nor eyebrows, NoFaceFound.
- iris: a ring between the pupil and the iris edge in both eyes, kept inside the
  eye opening (the eyelids cover part of the iris), without catchlights (very
  bright) or pupil (very dark) pixels.
- paper: the largest bright, low-saturation, solid connected region among the
  background and "others" pixels that stays clear of the image's edges, so a
  white wall or a shirt running off the frame is not mistaken for the sheet.
  Optional: None when nothing qualifies.
- image_mean: the plain mean of the whole (downscaled) image, for gray-world.

Each region but image_mean is a robust mean: pixels sorted by luminance, the
darkest and brightest TRIM_FRACTION dropped, the rest averaged per channel, so
the colour stays coherent (no per-channel mixing) and shadows and shine fall out.

Thresholds (call). Every number below is the builder's first guess, to be tuned
with real selfies; they are module constants so tuning touches nothing else.
Luminance is Rec. 709 weights on the sRGB-encoded values, good enough to rank.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from coolhunter_api.domain.colour import RGB, HairSource, RegionSamples
from coolhunter_api.infrastructure.photo_decode import is_image, open_rgb
from coolhunter_api.infrastructure.photo_limit import PhotoLimit
from coolhunter_api.platform.errors import InvalidPhoto, NoFaceFound, TooDark

# selfie_multiclass_256x256 categories
BACKGROUND, HAIR, BODY_SKIN, FACE_SKIN, CLOTHES, OTHERS = range(6)

# face landmarker indices: iris centre then its four edge points, and the eye
# opening's contour in drawing order (MediaPipe's FACEMESH_*_EYE / *_IRIS sets)
RIGHT_IRIS = (468, 469, 470, 471, 472)
LEFT_IRIS = (473, 474, 475, 476, 477)
RIGHT_EYE_CONTOUR = (33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246)  # fmt: skip
LEFT_EYE_CONTOUR = (362, 382, 381, 380, 374, 373, 390, 249, 263, 466, 388, 387, 386, 385, 384, 398)  # fmt: skip
# each eyebrow's outline: FACEMESH_*_EYEBROW is two polylines, the upper edge
# (70-63-105-66-107, 300-293-334-296-336) and the lower (46-53-52-65-55,
# 276-283-282-295-285), both outer -> inner; upper then lower reversed closes it
RIGHT_EYEBROW_CONTOUR = (70, 63, 105, 66, 107, 55, 65, 52, 53, 46)
LEFT_EYEBROW_CONTOUR = (300, 293, 334, 296, 336, 285, 295, 282, 283, 276)
LANDMARKS_WITH_IRISES = 478

# (call) thresholds; see the module docstring
MAX_SIDE = 1024  # longest side the models see, in pixels
ERODE_FRACTION = 0.01  # mask erosion radius, as a fraction of the longest side
TRIM_FRACTION = 0.2  # dropped from each luminance end by robust_mean
MIN_SKIN_PIXELS = 400  # eroded face-skin pixels needed
MIN_HAIR_PIXELS = 100  # eroded hair pixels needed
MIN_BROW_PIXELS = 30  # kept eyebrow pixels needed, both brows together
BROW_MAX_SKIN_LUMA = 0.85  # brow pixels at least this share of skin luminance are skin
BROW_DARK_FRACTION = 0.5  # of the remaining brow pixels, the darkest share is kept
MIN_IRIS_PIXELS = 10  # ring pixels needed, both eyes together
MIN_IRIS_RADIUS_PX = 2.0  # a smaller iris is too few pixels to sample
PUPIL_FRACTION = 0.4  # the ring starts this far out from the iris centre...
IRIS_EDGE_FRACTION = 0.85  # ...and stops here, short of the limbal ring
HIGHLIGHT_LUMA = 0.75  # brighter ring pixels are catchlights
PUPIL_LUMA = 0.04  # darker ring pixels are pupil
TOO_DARK_IMAGE_LUMA = 0.08  # mean image luminance below this is too dark
TOO_DARK_SKIN_LUMA = 0.10  # robust skin luminance below this is too dark
PAPER_PIXEL_MIN_VALUE = 0.55  # a paper pixel's brightest channel
PAPER_PIXEL_MAX_SATURATION = 0.20  # a paper pixel's (max - min) / max
PAPER_MIN_AREA_FRACTION = 0.01  # of the image, after erosion
PAPER_MIN_SOLIDITY = 0.85  # area / convex hull area: a sheet is convex

_LUMA = np.array([0.2126, 0.7152, 0.0722])

Segment = Callable[[np.ndarray], np.ndarray]
"""HxWx3 uint8 RGB -> HxW uint8 category map."""
Landmark = Callable[[np.ndarray], Sequence[tuple[float, float]] | None]
"""HxWx3 uint8 RGB -> the first face's normalised (x, y) landmarks, or None."""


def luma(pixels: np.ndarray) -> np.ndarray:
    """Luminance of each sRGB pixel (last axis is RGB)."""
    return np.asarray(pixels, np.float64) @ _LUMA


def downscale(image: np.ndarray, max_side: int = MAX_SIDE) -> np.ndarray:
    """Shrink so the longest side is at most max_side; never enlarges."""
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= max_side:
        return image
    scale = max_side / longest
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def erosion_pixels(shape: tuple[int, ...]) -> int:
    return max(1, round(ERODE_FRACTION * max(shape[:2])))


def erode(mask: np.ndarray, pixels: int) -> np.ndarray:
    """Erode a boolean mask with a disc of radius `pixels` (the image edge does not erode)."""
    if pixels <= 0:
        return mask.astype(bool)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * pixels + 1,) * 2)
    return cv2.erode(mask.astype(np.uint8), kernel).astype(bool)


def _dilate(mask: np.ndarray, pixels: int) -> np.ndarray:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * pixels + 1,) * 2)
    return cv2.dilate(mask.astype(np.uint8), kernel).astype(bool)


def robust_mean(pixels: np.ndarray) -> RGB:
    """Mean of the pixels left once the darkest and brightest TRIM_FRACTION are dropped."""
    pixels = np.asarray(pixels, np.float64).reshape(-1, 3)
    count = len(pixels)
    if count == 0:
        raise ValueError("no pixels to average")
    cut = int(count * TRIM_FRACTION)
    kept = pixels[np.argsort(luma(pixels), kind="stable")[cut : count - cut]]
    mean = (kept if len(kept) else pixels).mean(axis=0).clip(0.0, 1.0)
    return (float(mean[0]), float(mean[1]), float(mean[2]))


def is_too_dark(image: np.ndarray) -> bool:
    """True when the image's mean luminance (sRGB 0..1) is below TOO_DARK_IMAGE_LUMA."""
    return float(luma(image.reshape(-1, 3)).mean()) < TOO_DARK_IMAGE_LUMA


def iris_ring_pixels(
    image: np.ndarray,
    centre: tuple[float, float],
    radius: float,
    eye_opening: np.ndarray | None = None,
) -> np.ndarray:
    """The pixels between pupil and iris edge, inside the eye opening if given,
    without catchlights or pupil. Returns an (N, 3) array, empty for a tiny iris."""
    if radius < MIN_IRIS_RADIUS_PX:
        return np.empty((0, 3), image.dtype)
    height, width = image.shape[:2]
    yy, xx = np.ogrid[:height, :width]
    distance_sq = (xx - centre[0]) ** 2 + (yy - centre[1]) ** 2
    ring = (distance_sq >= (PUPIL_FRACTION * radius) ** 2) & (
        distance_sq <= (IRIS_EDGE_FRACTION * radius) ** 2
    )
    if eye_opening is not None:
        ring &= eye_opening
    pixels = image[ring]
    brightness = luma(pixels)
    return pixels[(brightness < HIGHLIGHT_LUMA) & (brightness > PUPIL_LUMA)]


def find_paper(image: np.ndarray, categories: np.ndarray) -> RGB | None:
    """The robust colour of the white sheet, or None when no region qualifies."""
    height, width = image.shape[:2]
    brightest = image.max(axis=2)
    saturation = (brightest - image.min(axis=2)) / np.maximum(brightest, 1e-6)
    candidate = (
        (brightest >= PAPER_PIXEL_MIN_VALUE)
        & (saturation <= PAPER_PIXEL_MAX_SATURATION)
        & np.isin(categories, (BACKGROUND, OTHERS))
    )
    candidate = erode(candidate, erosion_pixels(image.shape))  # cut thin bridges
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        candidate.astype(np.uint8), connectivity=8
    )
    min_area = PAPER_MIN_AREA_FRACTION * height * width
    for label in sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA]):
        x, y, w, h, area = stats[label]
        if area < min_area:
            break
        if x == 0 or y == 0 or x + w == width or y + h == height:
            continue  # runs off the frame: a wall, a shirt, not a held sheet
        component = labels == label
        contours, _ = cv2.findContours(
            component.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        hull_area = cv2.contourArea(cv2.convexHull(np.vstack(contours)))
        if hull_area <= 0 or area / hull_area < PAPER_MIN_SOLIDITY:
            continue
        return robust_mean(image[component])
    return None


def _eye_openings(shape: tuple[int, ...], points: np.ndarray) -> np.ndarray:
    mask = np.zeros(shape[:2], np.uint8)
    for contour in (RIGHT_EYE_CONTOUR, LEFT_EYE_CONTOUR):
        polygon = np.round(points[list(contour)]).astype(np.int32)
        cv2.fillPoly(mask, [polygon], 1)
    return mask.astype(bool)


def eyebrow_pixels(
    image: np.ndarray, points: np.ndarray, skin_luma: float
) -> np.ndarray:
    """The darker, non-skin pixels inside both eyebrow outlines, as (N, 3)."""
    mask = np.zeros(image.shape[:2], np.uint8)
    for contour in (RIGHT_EYEBROW_CONTOUR, LEFT_EYEBROW_CONTOUR):
        polygon = np.round(points[list(contour)]).astype(np.int32)
        cv2.fillPoly(mask, [polygon], 1)
    pixels = image[mask.astype(bool)]
    brightness = luma(pixels)
    not_skin = brightness < BROW_MAX_SKIN_LUMA * skin_luma
    pixels, brightness = pixels[not_skin], brightness[not_skin]
    keep = int(len(pixels) * BROW_DARK_FRACTION)
    return pixels[np.argsort(brightness, kind="stable")[:keep]]


def measure(
    image: np.ndarray,
    categories: np.ndarray,
    landmarks: Sequence[tuple[float, float]],
) -> RegionSamples:
    """Region colours of a float sRGB image (0..1) from its category map and landmarks."""
    height, width = image.shape[:2]
    if len(landmarks) < LANDMARKS_WITH_IRISES:
        raise NoFaceFound("no iris landmarks")
    if categories.shape != (height, width):
        categories = cv2.resize(
            categories.astype(np.uint8),
            (width, height),
            interpolation=cv2.INTER_NEAREST,
        )
    points = np.asarray(landmarks, np.float64)[:, :2] * (width, height)
    eyes = _eye_openings(image.shape, points)
    pixels = erosion_pixels(image.shape)

    skin_mask = erode(categories == FACE_SKIN, pixels) & ~_dilate(eyes, pixels)
    if skin_mask.sum() < MIN_SKIN_PIXELS:
        raise NoFaceFound("too little face skin")
    skin = robust_mean(image[skin_mask])
    skin_luma = float(luma(np.array(skin)))
    if skin_luma < TOO_DARK_SKIN_LUMA:
        raise TooDark

    hair_source: HairSource = "hair"
    hair_mask = erode(categories == HAIR, pixels)
    if hair_mask.sum() >= MIN_HAIR_PIXELS:
        hair = robust_mean(image[hair_mask])
    else:
        brows = eyebrow_pixels(image, points, skin_luma)
        if len(brows) < MIN_BROW_PIXELS:
            raise NoFaceFound("neither hair nor eyebrows visible")
        hair, hair_source = robust_mean(brows), "eyebrows"

    rings = []
    for centre, *edges in (RIGHT_IRIS, LEFT_IRIS):
        radius = float(np.linalg.norm(points[edges] - points[centre], axis=1).mean())
        rings.append(iris_ring_pixels(image, tuple(points[centre]), radius, eyes))
    iris = np.concatenate(rings)
    if len(iris) < MIN_IRIS_PIXELS:
        raise NoFaceFound("irises not visible")

    mean = image.reshape(-1, 3).mean(axis=0, dtype=np.float64).clip(0.0, 1.0)
    return RegionSamples(
        skin=skin,
        hair=hair,
        iris=robust_mean(iris),
        image_mean=(float(mean[0]), float(mean[1]), float(mean[2])),
        paper=find_paper(image, categories),
        hair_source=hair_source,
    )


class MediaPipeFaceAnalyser:
    """FaceAnalyser over two model runners; `from_paths` builds the real, lazy ones."""

    def __init__(
        self,
        segment: Segment,
        landmark: Landmark,
        max_pixels: int,
        limit: PhotoLimit | None = None,
    ) -> None:
        self._limit = limit or PhotoLimit()
        self._segment = segment
        self._landmark = landmark
        self._max_pixels = max_pixels

    @classmethod
    def from_paths(
        cls, segmenter: Path, landmarker: Path, max_pixels: int
    ) -> MediaPipeFaceAnalyser:
        return cls(LazySegmenter(segmenter), LazyLandmarker(landmarker), max_pixels)

    async def analyse(self, image: bytes) -> RegionSamples:
        return await self._limit.run(self._analyse, image)

    def _analyse(self, data: bytes) -> RegionSamples:
        if not is_image(data):
            raise InvalidPhoto
        rgb = np.array(open_rgb(data, self._max_pixels, max_side=MAX_SIDE), np.uint8)
        image = rgb.astype(np.float32) / 255.0
        if is_too_dark(image):
            raise TooDark
        landmarks = self._landmark(rgb)
        if landmarks is None:
            raise NoFaceFound
        return measure(image, self._segment(rgb), landmarks)


class _LazyTask:
    """A MediaPipe task built on first use; calls are serialised (tasks are not re-entrant)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._task: Any = None
        self._lock = threading.Lock()

    def _build(self, path: str) -> Any:
        raise NotImplementedError

    def _run(self, image: np.ndarray) -> Any:
        import mediapipe as mp

        with self._lock:
            if self._task is None:
                if not self._path.is_file():
                    raise FileNotFoundError(
                        f"{self._path} is missing; run "
                        "`python -m coolhunter_api.entrypoints.fetch_models`"
                    )
                self._task = self._build(str(self._path))
            frame = mp.Image(image_format=mp.ImageFormat.SRGB, data=image)
            return self._call(frame)

    def _call(self, frame: Any) -> Any:
        raise NotImplementedError


class LazySegmenter(_LazyTask):
    def _build(self, path: str) -> Any:
        from mediapipe.tasks.python import BaseOptions, vision

        options = vision.ImageSegmenterOptions(
            base_options=BaseOptions(model_asset_path=path),
            running_mode=vision.RunningMode.IMAGE,
            output_category_mask=True,
            output_confidence_masks=False,
        )
        return vision.ImageSegmenter.create_from_options(options)

    def _call(self, frame: Any) -> np.ndarray:
        result = self._task.segment(frame)
        return np.array(result.category_mask.numpy_view(), np.uint8).squeeze()

    def __call__(self, image: np.ndarray) -> np.ndarray:
        return self._run(image)


class LazyLandmarker(_LazyTask):
    def _build(self, path: str) -> Any:
        from mediapipe.tasks.python import BaseOptions, vision

        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=path),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
        )
        return vision.FaceLandmarker.create_from_options(options)

    def _call(self, frame: Any) -> list[tuple[float, float]] | None:
        result = self._task.detect(frame)
        if not result.face_landmarks:
            return None
        return [(point.x, point.y) for point in result.face_landmarks[0]]

    def __call__(self, image: np.ndarray) -> list[tuple[float, float]] | None:
        return self._run(image)
