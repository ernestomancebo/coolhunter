"""A garment's colours, read from the pixels under its mask.

The mask is eroded so the background bleeding into the edge does not count. Each
sampled pixel is named by the closest listed colour; a name's share is its part
of the sample and its CIELAB value the median of its pixels.
"""

import cv2
import numpy as np

from coolhunter_api.domain.closet import GarmentColour, nearest_colour_name
from coolhunter_api.infrastructure.mediapipe_face import erode, erosion_pixels

MAX_SAMPLES = 20_000
SEED = 0
MIN_SHARE = 0.1
MAX_COLOURS = 3


def garment_colours(rgb: np.ndarray, mask: np.ndarray) -> tuple[GarmentColour, ...]:
    """Up to MAX_COLOURS colours of at least MIN_SHARE, the largest first.

    `rgb` is HxWx3 uint8 and `mask` a non-empty HxW boolean array.
    """
    core = erode(mask, erosion_pixels(rgb.shape))
    pixels = rgb[core if core.any() else mask]
    if len(pixels) > MAX_SAMPLES:
        rng = np.random.default_rng(SEED)
        pixels = pixels[rng.choice(len(pixels), MAX_SAMPLES, replace=False)]
    # one lookup per distinct value
    values, inverse = np.unique(pixels, axis=0, return_inverse=True)
    scaled = values.reshape(-1, 1, 3).astype(np.float32) / 255.0
    lab = cv2.cvtColor(scaled, cv2.COLOR_RGB2LAB).reshape(-1, 3)
    names = np.array(
        [nearest_colour_name((float(light), float(a), float(b))) for light, a, b in lab]
    )
    lab, names = lab[inverse.ravel()], names[inverse.ravel()]

    colours = []
    for name in dict.fromkeys(names.tolist()):
        group = names == name
        share = float(group.mean())
        if share < MIN_SHARE:
            continue
        light, a, b = np.median(lab[group], axis=0)
        colours.append(
            GarmentColour(
                name=name, lab=(float(light), float(a), float(b)), share=share
            )
        )
    colours.sort(key=lambda colour: (-colour.share, colour.name))
    return tuple(colours[:MAX_COLOURS])
