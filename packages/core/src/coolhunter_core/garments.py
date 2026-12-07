"""Catalog-free half of the outfit matcher: find the people and the garments of one photo and tie each garment to a person.

Imports nothing from the catalog, index or fusion modules, so it never loads faiss.
"""

import numpy as np
from PIL import Image

from coolhunter_core import association, person_first
from coolhunter_core.people import person_masks
from coolhunter_core.segmentation import crop


def mask_box(mask):
    """[x1, y1, x2, y2] of the mask's pixels, or None for an empty mask."""
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    return [int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1]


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


class OutfitFinder:
    """Finds the people and the garments of a photo, grouped by person association, without any catalog.

    `strategy` picks how the garments are segmented (see `person_first`). `segmenter` and `person_model` are the
    garment and COCO person segmentation models. `style` is the crop style of each garment's `crop`.
    """

    def __init__(
        self,
        segmenter,
        person_model,
        conf=0.3,
        proximity=True,
        strategy="whole",
        style="masked",
    ):
        if strategy not in person_first.STRATEGIES:
            raise ValueError(
                f"unknown segmentation strategy {strategy!r}: one of {', '.join(person_first.STRATEGIES)}"
            )
        self.segmenter = segmenter
        self.person_model = person_model
        self.conf = conf
        self.proximity = proximity  # tie an unowned carried bag to the person it hangs next to, see associate
        self.strategy = strategy
        self.style = style

    def find(self, photo):
        """`photo` is a path or a PIL image. {"people": [{"index", "box", "score", "mask"}], "garments": [...], "notes": [...]}.

        One garment per shown group, in segmentation order: {"id", "class", "score", "box", "mask", "region",
        "association" ({"status", "person", "share", "reason"}), "crop"} (a PIL image, None when the mask is
        unusable), plus "split_from" on a piece of a split mask and, for a paired-class garment assigned to a person,
        "instances" and "instance_boxes". Unknown and duplicate garments are included: see association["status"].
        """
        if isinstance(photo, Image.Image):
            image = photo.convert("RGB")
        else:
            with Image.open(photo) as handle:
                image = handle.convert("RGB")
        found = person_masks(self.person_model, photo, self.conf)
        entries, notes = person_first.segment_photo(
            self.strategy,
            self.segmenter,
            photo,
            found,
            proximity=self.proximity,
        )
        garments = []
        for group in group_paired(entries):
            entry = group[0]
            garment = {
                "id": entry["id"],
                "class": entry["class"],
                "score": entry["score"],
                "box": mask_box(entry["mask"]),
                "mask": entry["mask"],
                "region": association.REGION_GROUP[entry["class"]],
                "association": {
                    key: entry[key] for key in ("status", "person", "share", "reason")
                },
                "crop": crop(image, entry["mask"], self.style),
            }
            if entry["split_from"] is not None:
                garment["split_from"] = entry["split_from"]
            if entry["status"] == "assigned" and entry["class"] in association.PAIRED:
                garment["instances"] = len(group)
                garment["instance_boxes"] = [mask_box(e["mask"]) for e in group]
            garments.append(garment)
        return {
            "people": [
                {
                    "index": n,
                    "box": [float(v) for v in p["box"]],
                    "score": p["conf"],
                    "mask": p["mask"],
                }
                for n, p in enumerate(found)
            ],
            "garments": garments,
            "notes": (
                [] if found else ["no person detected: every garment is unassigned"]
            )
            + notes,
        }
