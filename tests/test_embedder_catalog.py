"""The Myntra catalog table must map article types into our 12 classes and skip unusable rows."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import catalog


def build(root, products, csv_extra=()):
    base = root / "fashion-dataset"
    (base / "images").mkdir(parents=True)
    (base / "styles").mkdir()
    lines = [
        "id,gender,masterCategory,subCategory,articleType,baseColour,season,year,usage,productDisplayName"
    ]
    for pid, article_type, image, js in products:
        lines.append(
            f"{pid},CsvGender,Apparel,Topwear,{article_type},CsvColour,Fall,2011,Casual,name"
        )
        if image == "ok":
            Image.new("RGB", (8, 8), "red").save(base / "images" / f"{pid}.jpg")
        elif image == "corrupt":
            (base / "images" / f"{pid}.jpg").write_bytes(b"not an image")
        if js is not None:
            (base / "styles" / f"{pid}.json").write_text(json.dumps(js))
    (base / "styles.csv").write_text("\n".join(lines) + "\n")
    return root


def style(colour, gender):
    return {"data": {"baseColour": colour, "gender": gender}}


class TableTest(unittest.TestCase):
    def test_known_types(self):
        t = catalog.ARTICLE_TYPE_TO_CLASS
        self.assertEqual(t["Tshirts"], "top")
        self.assertEqual(t["Casual Shoes"], "footwear")
        self.assertEqual(t["Jeans"], "pants")
        self.assertEqual(t["Handbags"], "bag")
        self.assertEqual(t["Caps"], "headwear")
        self.assertIsNone(t["Watches"])

    def test_values_are_our_classes_or_none(self):
        ours = {
            "bag",
            "belt",
            "footwear",
            "outer",
            "dress",
            "sunglasses",
            "pants",
            "top",
            "shorts",
            "skirt",
            "headwear",
            "scarf/tie",
        }
        self.assertLessEqual(set(catalog.ARTICLE_TYPE_TO_CLASS.values()) - {None}, ours)


class LoadCatalogTest(unittest.TestCase):
    def test_rows_stats_and_skips(self):
        with TemporaryDirectory() as tmp:
            root = build(
                Path(tmp),
                [
                    (1, "Tshirts", "ok", style("Navy Blue", "Men")),
                    (2, "Jeans", "missing", style("Blue", "Men")),
                    (3, "Zebra Hats", "ok", style("Pink", "Women")),
                    (4, "Shirts", "corrupt", style("White", "Men")),
                    (5, "Shirts", "ok", None),
                ],
            )
            rows, stats = catalog.load_catalog(root)
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(sorted(by_id), [1, 3, 5])
        self.assertEqual(
            set(by_id[1]),
            {"id", "path", "article_type", "our_class", "colour", "gender"},
        )
        self.assertEqual(by_id[1]["colour"], "Navy Blue")
        self.assertEqual(by_id[1]["gender"], "Men")
        self.assertEqual(by_id[1]["our_class"], "top")
        self.assertEqual(by_id[1]["path"].name, "1.jpg")
        self.assertIsNone(by_id[3]["our_class"])
        self.assertEqual(by_id[5]["colour"], "CsvColour")
        self.assertEqual(by_id[5]["gender"], "CsvGender")
        self.assertEqual(
            stats,
            {"rows": 3, "missing_image": 1, "unreadable_image": 1, "unmapped_types": 1},
        )


if __name__ == "__main__":
    unittest.main()
