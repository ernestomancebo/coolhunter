"""Single-photo matching chain: segment a street photo, cut each garment out, embed it and search the catalog.

One garment per class per photo (the most confident one). Each garment is searched against the catalog rows of
its own class only, like production. A garment that cannot be searched is still returned, with no items and a note.
"""

import sys
from pathlib import Path

import numpy as np
from coolhunter_core import fusion
from coolhunter_core.catalog import cached_catalog
from coolhunter_core.index import rows_by_class, search
from coolhunter_core.segmentation import best_per_slot, crop, segmenter_queries
from PIL import Image

_EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(_EXPERIMENTS / "outfit_assembly"),
]  # outfit_build, presence and the rest of outfit_assembly, which run.py imports after this module
from coolhunter_core import association, person_first
from coolhunter_core.people import DEFAULT_WEIGHTS, person_masks


def mask_box(mask):
    """[x1, y1, x2, y2] of the mask's pixels, or None for an empty mask."""
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    return [int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1]


class SingleRetriever:
    """One embedder, one index: the items of a crop are its cosine nearest rows of the class."""

    def __init__(self, embedder, index):
        self.embedder = embedder
        self.index = index

    def embed(self, crops):
        """One query per crop."""
        return list(self.embedder.embed(crops))

    def rank(self, query, class_rows, k):
        """[(row index, cosine score, {})] best first."""
        found, scores = search(self.index, query[None, :], k, subset=class_rows)
        return [
            (int(j), float(s), {})
            for j, s in zip(found[0], scores[0], strict=True)
            if j >= 0
        ]


class RrfRetriever:
    """Reciprocal rank fusion of several embedders: the items of a crop are the fused top of the class's rows."""

    def __init__(self, embedders, indexes, depth=fusion.DEPTH):
        self.embedders = embedders  # {name: embedder}
        self.indexes = indexes  # {name: index}
        self.depth = depth

    def embed(self, crops):
        """One query per crop: {name: (1, d) vector in that model's space}."""
        vectors = {
            name: embedder.embed(crops) for name, embedder in self.embedders.items()
        }
        return [
            {name: vecs[n][None, :] for name, vecs in vectors.items()}
            for n in range(len(crops))
        ]

    def rank(self, query, class_rows, k):
        """[(row index, fused score, {"ranks": {name: 1-based rank or None}})] best first."""
        lists = fusion.deep_lists(self.indexes, query, class_rows, self.depth)
        fused = fusion.rrf_scored(list(lists.values()))[:k]
        return [
            (
                row,
                float(score),
                {
                    "ranks": {
                        name: found.index(row) + 1 if row in found else None
                        for name, found in lists.items()
                    }
                },
            )
            for row, score in fused
        ]


class Matcher:
    """Matches the garments of one photo to catalog items. `rows` is the catalog the indexes were built from, in order.

    `retriever` has `embed(crops)` (one query per crop) and `rank(query, class_rows, k)` (see SingleRetriever).
    """

    def __init__(self, segmenter, retriever, rows, style="masked"):
        self.segmenter = segmenter
        self.retriever = retriever
        self.rows = rows
        self.style = style
        self.by_class = rows_by_class([row["our_class"] for row in rows])

    @classmethod
    def single(cls, segmenter, embedder, index, rows, style="masked"):
        return cls(segmenter, SingleRetriever(embedder, index), rows, style)

    @classmethod
    def rrf(
        cls, segmenter, embedders, indexes, rows, style="masked", depth=fusion.DEPTH
    ):
        return cls(segmenter, RrfRetriever(embedders, indexes, depth), rows, style)

    @classmethod
    def from_paths(
        cls,
        segmenter_path,
        embedder_name,
        cache_dir,
        catalog_root,
        device="mps",
        style="masked",
    ):
        """Load the segmenter, the embedder(s) (`rrf` is dinov2 and fashionclip fused), the (cached) catalog and indexes."""
        from coolhunter_core.embedders import load_embedder
        from coolhunter_core.index import build_index
        from ultralytics import YOLO

        rows, _ = cached_catalog(catalog_root, cache_dir)
        segmenter = YOLO(str(segmenter_path))
        names = fusion.INPUTS if embedder_name == fusion.FUSED else (embedder_name,)
        embedders = {name: load_embedder(name, device) for name in names}
        indexes = {
            name: build_index(embedder, rows, cache_dir, verbose=True)
            for name, embedder in embedders.items()
        }
        if embedder_name == fusion.FUSED:
            return cls.rrf(segmenter, embedders, indexes, rows, style)
        return cls.single(
            segmenter, embedders[embedder_name], indexes[embedder_name], rows, style
        )

    def match(self, photo_path, k=5):
        """{"photo": path, "garments": [{"class", "score", "box", "items", ["note"]}]}; items best score first.

        Items carry id, path, score, article_type, colour; with rrf the score is the fused score and `ranks` is
        added: {model: 1-based rank in that model's class-filtered list, or None}.
        """
        with Image.open(photo_path) as handle:
            image = handle.convert("RGB")
        queries = best_per_slot(segmenter_queries(self.segmenter, [photo_path]))
        return {
            "photo": str(Path(photo_path)),
            "garments": self.retrieve(image, queries, k),
        }

    def retrieve(self, image, queries, k):
        """One garment dict per query, in order, with its catalog items (see `match`)."""
        garments, pieces = [], []
        for query in queries:
            garment = {
                "class": query["our_class"],
                "score": query["score"],
                "box": mask_box(query["mask"]),
                "items": [],
            }
            garments.append(garment)
            piece = crop(image, query["mask"], self.style)
            if piece is None:
                garment["note"] = (
                    "crop unusable: the mask is empty or its box is under 32 px"
                )
            elif not self.by_class.get(query["our_class"]):
                garment["note"] = f"no catalog rows for class {query['our_class']}"
            else:
                pieces.append((garment, piece))
        if pieces:
            vectors = self.retriever.embed([piece for _, piece in pieces])
            for (garment, _), vector in zip(pieces, vectors, strict=True):
                garment["items"] = [
                    {
                        "id": self.rows[j]["id"],
                        "path": str(self.rows[j]["path"]),
                        "score": score,
                        "article_type": self.rows[j]["article_type"],
                        "colour": self.rows[j]["colour"],
                        **extra,
                    }
                    for j, score, extra in self.retriever.rank(
                        vector, self.by_class[garment["class"]], k
                    )
                ]
        return garments


class OutfitMatcher:
    """Groups the matched garments of a photo by person: person instance masks, mask association, no pose.

    Every segmenter instance is searched (not one per class). A garment mask spanning several people is split into
    one piece per person and each piece is searched with its own crop. A person's instances of a paired class
    (footwear) are one item. Garments that cannot be tied to one person with confidence, and duplicates of a garment
    the same person already has (same class, overlapping masks, see `association.dedupe`), go to `unassigned`. Distinct
    same-class items of one person (masks that hardly overlap) are separate garments of that person.

    `strategy` picks how the garments are segmented (see `person_first`): "whole" (default) segments the whole photo;
    "person_first" segments a padded crop of each detected person and falls back to the whole photo when no crop can
    be run (then `notes` says so).
    """

    def __init__(
        self, matcher, person_model, conf=0.3, proximity=True, strategy="whole"
    ):
        if strategy not in person_first.STRATEGIES:
            raise ValueError(
                f"unknown segmentation strategy {strategy!r}: one of {', '.join(person_first.STRATEGIES)}"
            )
        self.strategy = strategy
        self.proximity = proximity  # tie an unowned carried bag to the person it hangs next to, see associate
        self.matcher = matcher
        self.person_model = person_model  # a COCO segmentation model (person = class 0), see person_masks
        self.conf = conf

    @classmethod
    def from_paths(
        cls,
        segmenter_path,
        embedder_name,
        cache_dir,
        catalog_root,
        person_weights=DEFAULT_WEIGHTS,
        device="mps",
        style="masked",
        conf=0.3,
        proximity=True,
        strategy="whole",
    ):
        from ultralytics import YOLO

        matcher = Matcher.from_paths(
            segmenter_path, embedder_name, cache_dir, catalog_root, device, style
        )
        return cls(matcher, YOLO(str(person_weights)), conf, proximity, strategy)

    def match(self, photo_path, k=5):
        """{"photo", "people": [{"person": {"index", "box", "score"}, "garments": [...]}], "unassigned": [...], "notes"}.

        A garment is the Matcher's garment dict plus "id" ("<n>", or "<n>-s<k>" for a piece of a split mask, k counting pieces left to right),
        "split_from" on a piece (the parent's id), "association" ({"status", "person", "share", "reason"}) and
        "region" (head, upper, lower, full, feet or accessory). A paired-class garment assigned to a person also has
        "instances" (how many were grouped) and "instance_boxes"; its items come from the most confident instance.
        """
        with Image.open(photo_path) as handle:
            image = handle.convert("RGB")
        people = person_masks(self.person_model, photo_path, self.conf)
        entries, notes = person_first.segment_photo(
            self.strategy,
            self.matcher.segmenter,
            photo_path,
            people,
            proximity=self.proximity,
        )
        groups = self.group_paired(entries)
        shown = [group[0] for group in groups]
        garments = self.matcher.retrieve(
            image,
            [
                {"our_class": e["class"], "score": e["score"], "mask": e["mask"]}
                for e in shown
            ],
            k,
        )
        out = {
            "photo": str(Path(photo_path)),
            "people": [
                {
                    "person": {
                        "index": n,
                        "box": [float(v) for v in p["box"]],
                        "score": p["conf"],
                    },
                    "garments": [],
                }
                for n, p in enumerate(people)
            ],
            "unassigned": [],
            "notes": (
                [] if people else ["no person detected: every garment is unassigned"]
            )
            + notes,
        }
        for garment, group in zip(garments, groups, strict=True):
            entry = group[0]
            garment["id"] = entry["id"]
            if entry["split_from"] is not None:
                garment["split_from"] = entry["split_from"]
            garment["association"] = {
                key: entry[key] for key in ("status", "person", "share", "reason")
            }
            garment["region"] = association.REGION_GROUP[garment["class"]]
            if entry["status"] == "assigned" and entry["class"] in association.PAIRED:
                garment["instances"] = len(group)
                garment["instance_boxes"] = [mask_box(e["mask"]) for e in group]
            target = (
                out["people"][entry["person"]]["garments"]
                if entry["status"] == "assigned"
                else out["unassigned"]
            )
            target.append(garment)
        return out

    @staticmethod
    def group_paired(entries):
        """Lists of entries, one per item shown: assigned instances of a paired class held by one person are grouped
        (most confident first, the group sits where its first instance was); every other entry is a group of one."""
        groups, slots = [], {}
        for entry in entries:
            if entry["status"] == "assigned" and entry["class"] in association.PAIRED:
                slot = (entry["person"], entry["class"])
                if slot not in slots:
                    slots[slot] = []
                    groups.append(slots[slot])
                slots[slot].append(entry)
            else:
                groups.append([entry])
        for group in groups:
            group.sort(key=lambda e: -e["score"])
        return groups
