"""Person detection and instance masks from ultralytics models (COCO class 0 = person).

`detect` gives person boxes from a detection model; `person_masks` gives boxes and full-resolution masks from a
segmentation model (default weights yolo11n-seg.pt).
"""

from PIL import Image

DEFAULT_WEIGHTS = "yolo11n-seg.pt"


def predict(model, source, conf=0.3, **options):
    """The ultralytics result for the person class (COCO class 0) of one photo, a path or a PIL image; options go to
    `model.predict`."""
    if not isinstance(source, Image.Image):
        source = str(source)
    return model.predict(source, classes=[0], conf=conf, verbose=False, **options)[0]


def detect(model, source, conf=0.3):
    """Person boxes ({"conf", "xyxy"} in pixels) and the photo height, from an ultralytics detection model."""
    result = predict(model, source, conf)
    boxes = [
        {"conf": float(score), "xyxy": [float(v) for v in xyxy]}
        for xyxy, score in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())
    ]
    return boxes, int(result.orig_shape[0])


def person_masks(model, source, conf=0.3):
    """[{"box": [x1, y1, x2, y2], "conf": float, "mask": bool HxW}] at the photo's resolution (retina masks)."""
    result = predict(model, source, conf, retina_masks=True)
    if result.masks is None:
        return []
    masks = result.masks.data.cpu().numpy() > 0.5
    return [
        {"box": [float(v) for v in xyxy], "conf": float(score), "mask": mask}
        for xyxy, score, mask in zip(
            result.boxes.xyxy.tolist(), result.boxes.conf.tolist(), masks, strict=True
        )
    ]
