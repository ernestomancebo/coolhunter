"""The model files the shopper runs, pinned by URL, size and sha256.

The two MediaPipe models come from Google's MediaPipe model storage, at version 1
rather than `latest` so a silent upstream change fails the checksum instead of
changing results. The garment cutout model, U2-Netp, comes from the rembg release
(docs/research/closet-reading-checks.md).
`python -m coolhunter_api.entrypoints.fetch_models` downloads them (the image build
runs it); a file whose checksum does not match is never written in place.
"""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

_CHUNK = 1 << 20


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size: int


SELFIE_SEGMENTER = ModelFile(
    name="selfie_multiclass_256x256.tflite",
    url=(
        "https://storage.googleapis.com/mediapipe-models/image_segmenter/"
        "selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite"
    ),
    sha256="c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0",
    size=16_371_837,
)

FACE_LANDMARKER = ModelFile(
    name="face_landmarker.task",
    url=(
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
        "face_landmarker/float16/1/face_landmarker.task"
    ),
    sha256="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    size=3_758_596,
)

GARMENT_CUTOUT = ModelFile(
    name="u2netp.onnx",
    url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
    sha256="309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8",
    size=4_574_861,
)

MODELS = (SELFIE_SEGMENTER, FACE_LANDMARKER, GARMENT_CUTOUT)


class ChecksumMismatch(Exception):
    """A downloaded model is not the pinned file."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def is_fetched(model: ModelFile, path: Path) -> bool:
    """True when `path` holds exactly the pinned file."""
    return (
        path.is_file()
        and path.stat().st_size == model.size
        and _sha256(path) == model.sha256
    )


def fetch(model: ModelFile, path: Path, client: httpx.Client) -> bool:
    """Download `model` to `path` unless it is already there; True when downloaded.

    The bytes go to a .part file beside `path` and replace it only once the size
    and sha256 match. Raises ChecksumMismatch, or httpx errors for a failed request.
    """
    if is_fetched(model, path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    received = 0
    try:
        with (
            client.stream("GET", model.url, follow_redirects=True) as response,
            part.open("wb") as file,
        ):
            response.raise_for_status()
            for chunk in response.iter_bytes(_CHUNK):
                received += len(chunk)
                if received > model.size:
                    raise ChecksumMismatch(f"{model.name}: larger than {model.size} B")
                digest.update(chunk)
                file.write(chunk)
        if received != model.size or digest.hexdigest() != model.sha256:
            raise ChecksumMismatch(f"{model.name}: sha256 does not match the pin")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return True
