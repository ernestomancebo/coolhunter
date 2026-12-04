"""Read the Myntra fashion-product-images catalog and map its article types into our 12 classes.

Our classes: bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear, scarf/tie.
A type mapped to a class is clearly one garment of that class. Known types with no class (watches, jewellery,
socks, ...) are listed as None. Types not listed at all are unseen and also come out as None; both count as
unmapped.
"""

import csv
import json
from pathlib import Path

from PIL import Image

ARTICLE_TYPE_TO_CLASS = {
    "Casual Shoes": "footwear",
    "Flats": "footwear",
    "Flip Flops": "footwear",
    "Formal Shoes": "footwear",
    "Heels": "footwear",
    "Sandals": "footwear",
    "Sports Sandals": "footwear",
    "Sports Shoes": "footwear",
    "Booties": "footwear",
    "Backpacks": "bag",
    "Handbags": "bag",
    "Clutches": "bag",
    "Duffel Bag": "bag",
    "Laptop Bag": "bag",
    "Messenger Bag": "bag",
    "Rucksacks": "bag",
    "Trolley Bag": "bag",
    "Belts": "belt",
    "Jackets": "outer",
    "Blazers": "outer",
    "Rain Jacket": "outer",
    "Nehru Jackets": "outer",
    "Shrug": "outer",
    "Waistcoat": "outer",
    "Dresses": "dress",
    "Sunglasses": "sunglasses",
    "Jeans": "pants",
    "Trousers": "pants",
    "Track Pants": "pants",
    "Capris": "pants",
    "Jeggings": "pants",
    "Leggings": "pants",
    "Lounge Pants": "pants",
    "Rain Trousers": "pants",
    "Tshirts": "top",
    "Shirts": "top",
    "Tops": "top",
    "Lounge Tshirts": "top",
    "Sweaters": "top",
    "Sweatshirts": "top",
    "Tunics": "top",
    "Shorts": "shorts",
    "Lounge Shorts": "shorts",
    "Skirts": "skirt",
    "Caps": "headwear",
    "Hat": "headwear",
    "Scarves": "scarf/tie",
    "Mufflers": "scarf/tie",
    "Stoles": "scarf/tie",
    "Ties": "scarf/tie",
    # known, no class in our taxonomy
    "Watches": None,
    "Socks": None,
    "Gloves": None,
    "Wallets": None,
    "Earrings": None,
    "Ring": None,
    "Bracelet": None,
    "Bangle": None,
    "Necklace and Chains": None,
    "Pendant": None,
    "Cufflinks": None,
    "Briefs": None,
    "Bra": None,
    "Umbrellas": None,
}


def load_catalog(root):
    """Return (rows, stats) for the catalog under root/fashion-dataset.

    Rows whose image is absent or unreadable are skipped and counted.
    """
    base = Path(root) / "fashion-dataset"
    rows = []
    stats = {"rows": 0, "missing_image": 0, "unreadable_image": 0, "unmapped_types": 0}
    with open(base / "styles.csv", newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            pid = int(record["id"])
            path = base / "images" / f"{pid}.jpg"
            if not path.is_file():
                stats["missing_image"] += 1
                continue
            try:
                with Image.open(path) as image:
                    image.verify()
            except OSError, SyntaxError, ValueError:
                stats["unreadable_image"] += 1
                continue
            data = {}
            style = base / "styles" / f"{pid}.json"
            if style.is_file():
                try:
                    data = (
                        json.loads(style.read_text(encoding="utf-8")).get("data") or {}
                    )
                except ValueError:
                    data = {}
            article_type = record["articleType"]
            our_class = ARTICLE_TYPE_TO_CLASS.get(article_type)
            if our_class is None:
                stats["unmapped_types"] += 1
            rows.append(
                {
                    "id": pid,
                    "path": path,
                    "article_type": article_type,
                    "our_class": our_class,
                    "colour": data.get("baseColour")
                    or record.get("baseColour")
                    or None,
                    "gender": data.get("gender") or record.get("gender") or None,
                }
            )
            stats["rows"] += 1
    return rows, stats


def cached_catalog(root, cache_dir, refresh=False):
    """load_catalog with a JSON cache (verifying every image header takes minutes on the full catalog)."""
    cache = Path(cache_dir) / "catalog.json"
    if cache.is_file() and not refresh:
        data = json.loads(cache.read_text())
        rows = [{**row, "path": Path(row["path"])} for row in data["rows"]]
        return rows, data["stats"]
    rows, stats = load_catalog(root)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(
            {
                "rows": [{**row, "path": str(row["path"])} for row in rows],
                "stats": stats,
            }
        )
    )
    return rows, stats
