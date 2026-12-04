"""Person instance masks from a COCO segmentation model (default weights yolo11n-seg.pt, class 0 = person)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oceans_snaps"))
import people

DEFAULT_WEIGHTS = "yolo11n-seg.pt"


def person_masks(model, path, conf=0.3):
    """[{"box": [x1, y1, x2, y2], "conf": float, "mask": bool HxW}] at the photo's resolution (retina masks)."""
    result = people.predict(model, path, conf, retina_masks=True)
    if result.masks is None:
        return []
    masks = result.masks.data.cpu().numpy() > 0.5
    return [
        {"box": [float(v) for v in xyxy], "conf": float(score), "mask": mask}
        for xyxy, score, mask in zip(
            result.boxes.xyxy.tolist(), result.boxes.conf.tolist(), masks, strict=True
        )
    ]
