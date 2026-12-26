"""The closet's GarmentCutter: U2-Netp on the container's CPU, nothing kept.

    bytes -> open_rgb (EXIF upright, HEIC) -> shrink to MAX_SIDE -> person check
          -> U2-Netp mask -> coverage -> colours -> WebP and JPEG

The photo lives only in memory for the call: no bytes are logged or written. Both
pictures are encoded from bare pixels with the background already painted over,
so neither carries metadata or anything of the background.

One photo is cut at a time, to bound memory: the PhotoLimit, shared with the face
analyser, keeps the turn until the worker thread ends, even when the caller is
cancelled. The model (docs/research/closet-reading-checks.md, preprocessing as
rembg does it) loads on first use.
"""

from __future__ import annotations

import io
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from coolhunter_api.application.ports import CutGarment, NeedsRetake
from coolhunter_api.infrastructure.garment_colours import garment_colours
from coolhunter_api.infrastructure.mediapipe_face import Landmark, Segment, downscale
from coolhunter_api.infrastructure.person_check import shows_a_person
from coolhunter_api.infrastructure.photo_decode import is_image, open_rgb
from coolhunter_api.infrastructure.photo_limit import PhotoLimit
from coolhunter_api.platform.errors import InvalidPhoto, PhotoTooLarge

MAX_SIDE = 1024  # longest side the models and the colours see
PICTURE_SIDE = 768  # longest side of the kept cutout
MIN_COVERAGE, MAX_COVERAGE = 0.05, 0.95  # of the photo the mask may take
GREY = 128
WEBP_QUALITY = 85
JPEG_QUALITY = 90

MODEL_SIDE = 320
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)

Mask = Callable[[np.ndarray], np.ndarray]
"""HxWx3 uint8 RGB -> HxW boolean array, true on the garment."""


class LazyU2Netp:
    """A Mask over an onnxruntime session made on first use (thread-safe)."""

    def __init__(self, path: Path, threads: int = 1) -> None:
        self._path = path
        self._threads = threads
        self._session: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._session is None:
                if not self._path.is_file():
                    raise FileNotFoundError(
                        f"{self._path} is missing; run "
                        "`python -m coolhunter_api.entrypoints.fetch_models`"
                    )
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = self._threads
                options.inter_op_num_threads = 1
                # idle threads sleep instead of taking CPU from the other models
                options.add_session_config_entry("session.intra_op.allow_spinning", "0")
                self._session = ort.InferenceSession(
                    str(self._path), options, providers=["CPUExecutionProvider"]
                )
            return self._session

    def __call__(self, image: np.ndarray) -> np.ndarray:
        session = self._load()
        size = (MODEL_SIDE, MODEL_SIDE)
        x = cv2.resize(image, size, interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
        x /= max(float(x.max()), 1e-6)
        x = ((x - _MEAN) / _STD).transpose(2, 0, 1)[None].astype(np.float32)
        y = session.run(None, {session.get_inputs()[0].name: x})[0][0, 0]
        y = (y - y.min()) / max(float(y.max() - y.min()), 1e-6)
        height, width = image.shape[:2]
        return cv2.resize(y, (width, height), interpolation=cv2.INTER_LINEAR) > 0.5


class OnnxGarmentCutter:
    """GarmentCutter over three model runners."""

    def __init__(
        self,
        segment: Segment,
        landmark: Landmark,
        mask: Mask,
        max_pixels: int,
        limit: PhotoLimit | None = None,
    ) -> None:
        self._segment = segment
        self._landmark = landmark
        self._mask = mask
        self._max_pixels = max_pixels
        self._limit = limit or PhotoLimit()

    async def cut(self, photo: bytes, *, allow_print: bool) -> CutGarment:
        return await self._limit.run(self._cut, photo, allow_print)

    def _cut(self, photo: bytes, allow_print: bool) -> CutGarment:
        rgb = self._decode(photo)
        if not allow_print and shows_a_person(rgb, self._segment, self._landmark):
            raise NeedsRetake("person")
        mask = self._mask(rgb)
        if not MIN_COVERAGE <= float(mask.mean()) <= MAX_COVERAGE:
            raise NeedsRetake("too_alike")
        colors = garment_colours(rgb, mask)
        on_grey = np.where(mask[..., None], rgb, np.uint8(GREY))
        alpha = mask.astype(np.uint8) * 255
        picture = np.dstack(
            (downscale(on_grey, PICTURE_SIDE), downscale(alpha, PICTURE_SIDE))
        )
        return CutGarment(
            picture=_encode(picture, "WEBP", WEBP_QUALITY),
            on_grey=_encode(on_grey, "JPEG", JPEG_QUALITY),
            colors=colors,
        )

    def _decode(self, photo: bytes) -> np.ndarray:
        if not is_image(photo):
            raise NeedsRetake("unreadable")
        try:
            image = open_rgb(photo, self._max_pixels, max_side=MAX_SIDE)
        except InvalidPhoto, PhotoTooLarge:
            raise NeedsRetake("unreadable") from None
        return np.array(image, np.uint8)


def _encode(pixels: np.ndarray, format: str, quality: int) -> bytes:
    # an image made from an array carries no EXIF, ICC profile or comment
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, format, quality=quality)
    return out.getvalue()
