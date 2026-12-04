"""Fakes shared by the embedder evaluation tests: a mean-colour embedder, a swatch catalog with its flat index,
the identity perturbation patch and fake ultralytics segmenters.

Import this after the test has put ml/experiments/embedder_eval on sys.path.
"""

from types import MappingProxyType, SimpleNamespace

import numpy as np

# isort: off
import torch
import faiss

# isort: on
from PIL import Image


class MeanColourEmbedder:
    """Unit-norm mean RGB of each image (raised to `power`, which makes two fakes rank differently); `calls` counts
    embed calls."""

    def __init__(self, name="meancolour", power=1.0):
        self.name = name
        self.power = power
        self.calls = 0

    def embed(self, images):
        self.calls += 1
        vectors = (
            np.stack(
                [
                    np.asarray(im.convert("RGB"), dtype=np.float32).mean(axis=(0, 1))
                    + 1e-3
                    for im in images
                ]
            )
            ** self.power
        )
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(
            np.float32
        )


def swatch_rows(root, specs, size=(40, 50)):
    """Catalog rows from (id, colour, article_type, our_class, colour name) specs, each a solid swatch saved as <id>.png."""
    rows = []
    for pid, colour, article_type, our_class, name in specs:
        path = root / f"{pid}.png"
        Image.new("RGB", size, colour).save(path)
        rows.append(
            {
                "id": pid,
                "path": path,
                "article_type": article_type,
                "our_class": our_class,
                "colour": name,
                "gender": None,
            }
        )
    return rows


def make_index(vectors):
    """A flat inner-product FAISS index over the vectors."""
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(np.ascontiguousarray(vectors, dtype=np.float32))
    return index


def catalog_index(embedder, rows):
    """make_index over the embeddings of the rows' images, in row order."""
    images = []
    for row in rows:
        with Image.open(row["path"]) as handle:
            images.append(handle.convert("RGB"))
    return make_index(embedder.embed(images))


def identity_perturb(test):
    """Make eval_a.perturb return the image unchanged for the duration of the test."""
    import eval_a

    real = eval_a.perturb
    eval_a.perturb = lambda image, seed: image
    test.addCleanup(setattr, eval_a, "perturb", real)


class FakeResult:
    """One ultralytics result: masks and boxes holding torch tensors (masks None for no detection)."""

    def __init__(self, masks, cls, conf):
        if masks is None:
            self.masks = None
        else:
            self.masks = type("Masks", (), {"data": masks})()
        self.boxes = type("Boxes", (), {"cls": cls, "conf": conf})()


class FakeModel:
    """Segmenter returning a prepared FakeResult per photo; `calls` records (source, kwargs)."""

    names = MappingProxyType({0: "top", 1: "person", 2: "bag"})

    def __init__(self, by_photo):
        self.by_photo = by_photo
        self.calls = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        return [self.by_photo[source]]


class BoxSegmenter:
    """Segmenter that returns the same box masks for any photo; `calls` counts predict calls."""

    names = MappingProxyType(
        {0: "top", 1: "pants", 2: "dress", 3: "skirt", 4: "footwear"}
    )

    def __init__(self, detections, shape):
        self.detections = detections  # (class id, score, (top, bottom, left, right))
        self.shape = shape
        self.calls = 0

    def predict(self, source, **kwargs):
        self.calls += 1
        masks = torch.zeros((len(self.detections), *self.shape))
        for n, (_, _, (top, bottom, left, right)) in enumerate(self.detections):
            masks[n, top:bottom, left:right] = 1.0
        cls = torch.tensor([float(d[0]) for d in self.detections])
        conf = torch.tensor([d[1] for d in self.detections])
        return [FakeResult(masks, cls, conf)]


class FakePersonModel:
    """Person model returning fixed person boxes (x1, y1, x2, y2, conf) for a photo of `shape`, recording its calls.

    With `masks` (one bool HxW array per box) it behaves like a segmentation model, with torch mask tensors; without,
    like a detection model (no masks).
    """

    def __init__(self, boxes, shape, masks=None):
        self.boxes = boxes
        self.shape = shape
        self.masks = masks
        self.calls = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        xyxy = np.array([b[:4] for b in self.boxes], dtype=float).reshape(-1, 4)
        conf = np.array([b[4] for b in self.boxes], dtype=float)
        masks = None
        if self.masks is not None:
            data = torch.tensor(
                np.array(self.masks, dtype=np.float32).reshape(-1, *self.shape)
            )
            masks = SimpleNamespace(data=data)
        return [
            SimpleNamespace(
                boxes=SimpleNamespace(xyxy=xyxy, conf=conf),
                masks=masks,
                orig_shape=self.shape,
            )
        ]


def rect_masks(shape, rects):
    """Bool masks of (top, bottom, left, right) rectangles."""
    out = []
    for top, bottom, left, right in rects:
        mask = np.zeros(shape, dtype=bool)
        mask[top:bottom, left:right] = True
        out.append(mask)
    return out


class CropSegmenter:
    """Segmenter for crop sources: answers call n with `responses[n]`, a list of (class id, score, (top, bottom, left,
    right)) rectangles in the coordinates of the source it was given (a PIL image, or `shape` for a path); `calls`
    records (source, kwargs)."""

    names = MappingProxyType(
        {0: "top", 1: "pants", 2: "dress", 3: "skirt", 4: "footwear", 5: "bag"}
    )

    def __init__(self, responses, shape=None):
        self.responses = responses
        self.shape = shape
        self.calls = []

    def predict(self, source, **kwargs):
        detections = self.responses[len(self.calls)]
        self.calls.append((source, kwargs))
        shape = (
            (source.height, source.width) if hasattr(source, "width") else self.shape
        )
        masks = torch.zeros((len(detections), *shape))
        for n, (_, _, (top, bottom, left, right)) in enumerate(detections):
            masks[n, top:bottom, left:right] = 1.0
        cls = torch.tensor([float(d[0]) for d in detections])
        conf = torch.tensor([d[1] for d in detections])
        return [FakeResult(masks, cls, conf)]
