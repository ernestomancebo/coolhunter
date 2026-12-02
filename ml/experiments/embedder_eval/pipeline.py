"""Single-photo matching chain: segment a street photo, cut each garment out, embed it and search the catalog.

One garment per class per photo (the most confident one). Each garment is searched against the catalog rows of
its own class only, like production. A garment that cannot be searched is still returned, with no items and a note.
"""

from pathlib import Path

import index as _index  # noqa: F401  (sets the OpenMP environment before faiss and torch load)
import numpy as np
from index import search
from PIL import Image
from queries import crop, segmenter_queries
from run import best_per_slot


def mask_box(mask):
    """[x1, y1, x2, y2] of the mask's pixels, or None for an empty mask."""
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    return [int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1]


class Matcher:
    """Matches the garments of one photo to catalog items. `rows` is the catalog the index was built from, in order."""

    def __init__(self, segmenter, embedder, index, rows, style="masked"):
        self.segmenter = segmenter
        self.embedder = embedder
        self.index = index
        self.rows = rows
        self.style = style
        self.by_class = {}
        for position, row in enumerate(rows):
            if row["our_class"]:
                self.by_class.setdefault(row["our_class"], []).append(position)

    @classmethod
    def from_paths(cls, segmenter_path, embedder_name, cache_dir, catalog_root, device="mps", style="masked"):
        """Load the segmenter, the embedder, the (cached) catalog and the (cached) index."""
        from embedders import load_embedder
        from index import build_index
        from run import cached_catalog
        from ultralytics import YOLO

        rows, _ = cached_catalog(catalog_root, cache_dir)
        embedder = load_embedder(embedder_name, device)
        return cls(YOLO(str(segmenter_path)), embedder, build_index(embedder, rows, cache_dir, verbose=True), rows, style)

    def match(self, photo_path, k=5):
        """{"photo": path, "garments": [{"class", "score", "box", "items", ["note"]}]}; items best score first."""
        with Image.open(photo_path) as handle:
            image = handle.convert("RGB")
        queries = best_per_slot(segmenter_queries(self.segmenter, [photo_path]))
        garments, pieces = [], []
        for query in queries:
            garment = {"class": query["our_class"], "score": query["score"], "box": mask_box(query["mask"]), "items": []}
            garments.append(garment)
            piece = crop(image, query["mask"], self.style)
            if piece is None:
                garment["note"] = "crop unusable: the mask is empty or its box is under 32 px"
            elif not self.by_class.get(query["our_class"]):
                garment["note"] = f"no catalog rows for class {query['our_class']}"
            else:
                pieces.append((garment, piece))
        if pieces:
            vectors = self.embedder.embed([piece for _, piece in pieces])
            for (garment, _), vector in zip(pieces, vectors, strict=True):
                found, scores = search(self.index, vector[None, :], k, subset=self.by_class[garment["class"]])
                garment["items"] = [
                    {"id": self.rows[int(j)]["id"], "path": str(self.rows[int(j)]["path"]), "score": float(s),
                     "article_type": self.rows[int(j)]["article_type"], "colour": self.rows[int(j)]["colour"]}
                    for j, s in zip(found[0], scores[0], strict=True) if j >= 0
                ]
        return {"photo": str(Path(photo_path)), "garments": garments}
