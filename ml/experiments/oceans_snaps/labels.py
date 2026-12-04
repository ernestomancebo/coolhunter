"""Translate OCEANS garment categories (Japanese) to English and map them into our 12 classes.

Every item ends up in one of three states:
  mapped       one of our 12 classes (bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts,
               skirt, headwear, scarf/tie)
  unsupported  a known item we have no class for (watch, rings, socks, gloves). Kept with a group name
               instead of being dropped, so we can tell "not in our taxonomy" from "forgotten".
  unknown      a label this table has not seen. Reported, never guessed.

The model has no "other" or "accessory" class (ModaNet has none), so unsupported items are never scored
against the segmenter. The table is hand-written; entries marked "not seen" were not in the first sample.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path


def garment(english, ours, ambiguous=False):
    return {
        "english": english,
        "our_class": ours,
        "group": None,
        "ambiguous": ambiguous,
    }


def other(english, group):
    return {"english": english, "our_class": None, "group": group, "ambiguous": False}


TABLE = {
    # footwear and headwear
    "シューズ": garment("shoes", "footwear"),
    "帽子": garment("hat", "headwear"),
    # lower body
    "パンツ": garment("pants", "pants"),
    "デニム": garment("jeans", "pants"),
    "ショートパンツ": garment("shorts", "shorts"),  # not seen
    "スカート": garment("skirt", "skirt"),  # not seen
    "ワンピース": garment("dress", "dress"),  # not seen
    "オーバーオール": garment(
        "overalls", "pants", ambiguous=True
    ),  # covers the legs but is also a one-piece
    # outerwear (the Notion plan puts cardigans with outerwear)
    "ジャケット": garment("jacket", "outer"),
    "ダウンジャケット": garment("down jacket", "outer"),
    "ダウンベスト": garment("down vest", "outer"),
    "ベスト": garment("vest", "outer"),
    "コート": garment("coat", "outer"),
    "Gジャン": garment("denim jacket", "outer"),
    "カーディガン": garment("cardigan", "outer"),
    "フリース": garment("fleece", "outer", ambiguous=True),
    # tops
    "カットソー": garment("cut-and-sew top", "top"),
    "Tシャツ": garment("t-shirt", "top"),
    "シャツ": garment("shirt", "top"),
    "ポロシャツ": garment("polo shirt", "top"),
    "スウェット": garment("sweatshirt", "top"),
    "パーカ": garment("hoodie", "top"),
    "ニット": garment("knit sweater", "top"),
    # accessories we do have a class for
    "バッグ": garment("bag", "bag"),
    "リュック": garment("backpack", "bag"),  # not seen
    "ベルト": garment("belt", "belt"),
    "眼鏡": garment("glasses", "sunglasses", ambiguous=True),  # may be clear glasses
    "サングラス": garment("sunglasses", "sunglasses"),  # not seen
    "スカーフ": garment("scarf", "scarf/tie"),
    "マフラー": garment("scarf", "scarf/tie"),  # not seen
    "ストール": garment("stole", "scarf/tie"),  # not seen
    "ネクタイ": garment("necktie", "scarf/tie"),  # not seen
    # known items with no class
    "腕時計": other("watch", "watch"),
    "アイウェア/腕時計": other(
        "eyewear or watch", "eyewear_watch"
    ),  # one category for two items: not guessed
    "リング": other("ring", "jewelry"),
    "ブレスレット": other("bracelet", "jewelry"),
    "バングル": other("bangle", "jewelry"),
    "ネックレス": other("necklace", "jewelry"),
    "ピアス": other("earring", "jewelry"),
    "靴下": other("socks", "hosiery"),
    "手袋": other("gloves", "gloves"),
}


def map_label(label):
    """Look a category up, ignoring the number OCEANS adds to a second item of the same kind (リング2)."""
    entry = TABLE.get(re.sub(r"\d+$", "", label))
    if entry is None:
        return {
            "label": label,
            "english": None,
            "our_class": None,
            "group": None,
            "ambiguous": False,
            "kind": "unknown",
        }
    return {
        "label": label,
        **entry,
        "kind": "mapped" if entry["our_class"] else "unsupported",
    }


def apply(source, target):
    """Map every item of every snap in a snaps.jsonl file, write the result, and return a summary."""
    summary = {
        "snaps": 0,
        "items": 0,
        "mapped": 0,
        "unsupported": Counter(),
        "unknown": Counter(),
    }
    with Path(source).open() as lines, Path(target).open("w") as out:
        for line in lines:
            snap = json.loads(line)
            items = [{**item, **map_label(item["category"])} for item in snap["items"]]
            classes = sorted({item["our_class"] for item in items if item["our_class"]})
            out.write(
                json.dumps(
                    {**snap, "items": items, "our_classes": classes}, ensure_ascii=False
                )
                + "\n"
            )
            summary["snaps"] += 1
            summary["items"] += len(items)
            for item in items:
                if item["kind"] == "mapped":
                    summary["mapped"] += 1
                elif item["kind"] == "unsupported":
                    summary["unsupported"][item["group"]] += 1
                else:
                    summary["unknown"][item["category"]] += 1
    summary["unsupported"], summary["unknown"] = (
        dict(summary["unsupported"]),
        dict(summary["unknown"]),
    )
    return summary


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--snaps", type=Path, default=Path("ml/datasets/oceans-snaps/snaps.jsonl")
    )
    parser.add_argument(
        "--out", type=Path, default=Path("ml/datasets/oceans-snaps/snaps-mapped.jsonl")
    )
    args = parser.parse_args()
    summary = apply(args.snaps, args.out)
    print(f"{summary['snaps']} snaps, {summary['items']} items -> {args.out}")
    print(f"  mapped to our classes: {summary['mapped']}")
    print(f"  unsupported (no class): {summary['unsupported']}")
    print(f"  unknown labels (add to TABLE): {summary['unknown']}")


if __name__ == "__main__":
    main()
