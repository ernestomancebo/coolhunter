"""The GarmentFinder port backed by coolhunter_core's OutfitFinder."""

import asyncio
import io
import threading
from typing import Any

import cv2
import numpy as np
from coolhunter_core.garments import OutfitFinder
from PIL import Image, ImageOps, UnidentifiedImageError

from coolhunter_api.application.ports import Finding, FoundGarment
from coolhunter_api.domain.garment import Association, Garment, Piece
from coolhunter_api.domain.photo import Box, Person, Photo
from coolhunter_api.platform.errors import InvalidPhoto

_POLYGON_EPSILON = 0.002  # of the contour's arc length


class CoreGarmentFinder:
    """Finds the people and garments of a photo with the core models; `version` names the model set."""

    def __init__(self, segmenter: Any, person_model: Any, version: str) -> None:
        self.version = version
        self._finder = OutfitFinder(segmenter, person_model)
        # The YOLO instances are shared and not thread-safe: photos queue here. The
        # lock is held inside the worker thread, so waiting never blocks the loop.
        self._lock = threading.Lock()

    async def find(self, photo: Photo) -> Finding:
        image = _decode(photo.content)
        found = await asyncio.to_thread(self._find_locked, image)
        return await asyncio.to_thread(_to_finding, found)

    def _find_locked(self, image: Image.Image) -> dict[str, Any]:
        with self._lock:
            return self._finder.find(image)


def _decode(content: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(content)) as handle:
            return ImageOps.exif_transpose(handle).convert("RGB")
    except UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError:
        raise InvalidPhoto("the upload is not a readable image") from None


def _to_finding(found: dict[str, Any]) -> Finding:
    notes = list(found["notes"])
    garments = []
    for raw in found["garments"]:
        if raw["box"] is None:  # an empty mask has no box and nothing to show
            notes.append(f"garment {raw['id']} has an empty mask and was dropped")
            continue
        garments.append(FoundGarment(garment=_garment(raw), crop=_png(raw["crop"])))
    people = tuple(
        Person(index=p["index"], box=_box(p["box"]), score=p["score"])
        for p in found["people"]
    )
    return Finding(people=people, garments=tuple(garments), notes=tuple(notes))


def _garment(raw: dict[str, Any]) -> Garment:
    fields = {
        "id": raw["id"],
        "class_name": raw["class"],
        "score": raw["score"],
        "box": _box(raw["box"]),
        "polygon": _polygon(raw["mask"], raw["box"]),
        "region": raw["region"],
        "association": Association(**raw["association"]),
    }
    split_from = raw.get("split_from")
    if split_from is not None:
        return Piece(split_from=split_from, **fields)
    return Garment(**fields)


def _box(values: list[float]) -> Box:
    x1, y1, x2, y2 = (float(v) for v in values)
    return Box(x1=x1, y1=y1, x2=x2, y2=y2)


def _polygon(mask: np.ndarray, box: list[int]) -> tuple[tuple[float, float], ...]:
    contours, _ = cv2.findContours(
        np.asarray(mask, dtype=np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if not contours:
        x1, y1, x2, y2 = (float(v) for v in box)
        return ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    largest = max(contours, key=cv2.contourArea)
    epsilon = _POLYGON_EPSILON * cv2.arcLength(largest, True)
    simplified = cv2.approxPolyDP(largest, epsilon, True)
    return tuple((float(x), float(y)) for x, y in simplified.reshape(-1, 2))


def _png(crop: Image.Image | None) -> bytes | None:
    if crop is None:
        return None
    buffer = io.BytesIO()
    crop.save(buffer, format="PNG")
    return buffer.getvalue()
