"""Does a photo of a garment show a person? Such a photo is not kept or sent on.

A face, or more skin than a hand holding the garment would show. A strong filter,
not a guarantee.
"""

import numpy as np

from coolhunter_api.infrastructure.mediapipe_face import (
    BODY_SKIN,
    FACE_SKIN,
    Landmark,
    Segment,
)

# shares of the whole photo above which someone is in it
FACE_SKIN_MAX = 0.02
BODY_SKIN_MAX = 0.08


def shows_a_person(rgb: np.ndarray, segment: Segment, landmark: Landmark) -> bool:
    """`rgb` is HxWx3 uint8. The segmenter runs only when no face is found."""
    if landmark(rgb) is not None:
        return True
    categories = segment(rgb)
    return bool(
        np.mean(categories == FACE_SKIN) > FACE_SKIN_MAX
        or np.mean(categories == BODY_SKIN) > BODY_SKIN_MAX
    )
