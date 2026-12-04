"""Mild contrast enhancement applied to a photo before the model sees it."""

import cv2
import numpy as np

# Fixed before looking at any result, so the settings are not fitted to validation.
DEFAULT = {"clip_limit": 2.0, "tile": 8}


def enhance(bgr, clip_limit=DEFAULT["clip_limit"], tile=DEFAULT["tile"]):
    """CLAHE on Lab lightness only; colour channels are left alone."""
    if clip_limit <= 0:
        raise ValueError("clip limit must be positive")
    lightness, a, b = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB))
    equalizer = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile, tile))
    return cv2.cvtColor(
        cv2.merge((equalizer.apply(lightness), a, b)), cv2.COLOR_LAB2BGR
    )


# Fixed before scoring: about the darkest 12% of validation photos (mean Lab lightness, 0-255).
DARK_BELOW = 100
TARGET = 128
MIN_GAMMA = 0.5


def lightness(bgr):
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[..., 0]


def is_dark(bgr):
    return lightness(bgr).mean() < DARK_BELOW


def brighten_dark(bgr):
    """Gamma on Lab lightness for dark photos only, aiming at a mid-grey average."""
    if not is_dark(bgr):
        return bgr
    l, a, b = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB))
    mean = max(l.mean(), 1) / 255
    gamma = max(MIN_GAMMA, min(1.0, np.log(TARGET / 255) / np.log(mean)))
    table = (255 * (np.arange(256) / 255) ** gamma).astype(np.uint8)
    return cv2.cvtColor(cv2.merge((cv2.LUT(l, table), a, b)), cv2.COLOR_LAB2BGR)
