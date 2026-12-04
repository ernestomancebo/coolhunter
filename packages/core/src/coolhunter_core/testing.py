"""Fakes shared by the tests: a mean-colour embedder, a swatch catalog with its flat index, fake ultralytics models
and Faker-backed metadata (catalog rows, person boxes).

Faker is only needed by the helpers that take a `faker.Faker` (installed with the `testing` extra); nothing here
imports it, so the module imports without it.
"""

from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import numpy as np

# isort: off
import torch
import faiss

# isort: on
from PIL import Image

from coolhunter_core.catalog import ARTICLE_TYPE_TO_CLASS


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


def fake_catalog_rows(fake, n, classes=None):
    """n catalog rows shaped like load_catalog's, with metadata from the seeded `faker.Faker` `fake` (no pixels).

    Ids are unique; `article_type` is drawn from ARTICLE_TYPE_TO_CLASS entries that have a class (restricted to
    `classes` when given) and `our_class` comes from that mapping; `path` is <id>.jpg (nothing is written).
    """
    types = sorted(
        t
        for t, c in ARTICLE_TYPE_TO_CLASS.items()
        if c is not None and (classes is None or c in classes)
    )
    ids = set()
    while len(ids) < n:
        ids.add(fake.random_int(min=1000, max=999999))
    rows = []
    for pid in sorted(ids):
        article_type = fake.random_element(types)
        rows.append(
            {
                "id": pid,
                "path": Path(f"{pid}.jpg"),
                "article_type": article_type,
                "our_class": ARTICLE_TYPE_TO_CLASS[article_type],
                "colour": fake.color_name(),
                "gender": fake.random_element(
                    ["Men", "Women", "Boys", "Girls", "Unisex"]
                ),
            }
        )
    fake.random.shuffle(rows)
    return rows


def fake_person(fake, width, height):
    """A person detection {"box": (x1, y1, x2, y2), "conf"} inside a width x height image (edges allowed).

    Needs width and height of at least 2."""
    x1 = fake.random_int(min=0, max=width - 2)
    y1 = fake.random_int(min=0, max=height - 2)
    x2 = fake.random_int(min=x1 + 1, max=width)
    y2 = fake.random_int(min=y1 + 1, max=height)
    return {"box": (x1, y1, x2, y2), "conf": fake.random_int(min=1, max=100) / 100}


def detect_box(top, bottom, conf=0.9):
    """A person box as FakeDetectModel takes it: x from 10 to 50, y from top to bottom."""
    return {"conf": conf, "xyxy": [10.0, float(top), 50.0, float(bottom)]}


class FakeDetectModel:
    """Stands in for an ultralytics detection model: returns the `detect_box` boxes configured for the photo's
    parent directory name (none for any other); `calls` records (source, kwargs)."""

    def __init__(self, by_name, height=1000):
        self.by_name = by_name
        self.height = height
        self.calls = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        found = self.by_name.get(Path(source).parent.name, [])
        boxes = SimpleNamespace(
            xyxy=np.array([b["xyxy"] for b in found], dtype=np.float32).reshape(-1, 4),
            conf=np.array([b["conf"] for b in found], dtype=np.float32),
        )
        return [SimpleNamespace(boxes=boxes, orig_shape=(self.height, 800))]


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
