"""Download the shopper's model files: `python -m coolhunter_api.entrypoints.fetch_models`.

Each file goes where the settings point (COOLHUNTER_SELFIE_SEGMENTER_WEIGHTS,
COOLHUNTER_FACE_LANDMARKER_WEIGHTS, COOLHUNTER_GARMENT_CUTOUT_WEIGHTS)
and is checked against its pinned sha256.
A file already in place and matching is left alone. Exits 1 on a mismatch.
"""

import sys
from collections.abc import Sequence

import httpx

from coolhunter_api.infrastructure.mediapipe_models import (
    MODELS,
    ChecksumMismatch,
    ModelFile,
    fetch,
)
from coolhunter_api.platform.settings import Settings

_TIMEOUT = httpx.Timeout(30.0, read=120.0)


def fetch_all(
    settings: Settings, client: httpx.Client, models: Sequence[ModelFile] = MODELS
) -> None:
    """Fetch the segmenter, landmarker and cutout model to their configured paths."""
    segmenter, landmarker, cutout = models
    for model, path in (
        (segmenter, settings.selfie_segmenter_weights),
        (landmarker, settings.face_landmarker_weights),
        (cutout, settings.garment_cutout_weights),
    ):
        downloaded = fetch(model, path, client)
        print(f"{model.name}: {'downloaded' if downloaded else 'already present'}")


def main() -> int:
    settings = Settings()
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            fetch_all(settings, client)
    except ChecksumMismatch as error:
        print(f"fetch_models: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
