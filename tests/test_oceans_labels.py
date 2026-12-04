"""OCEANS category labels must translate and map into our 12 classes without guessing."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/oceans_snaps"))
import labels

OUR_CLASSES = [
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
]


class MapLabelTest(unittest.TestCase):
    def test_garments_map_to_our_classes_with_an_english_name(self):
        expected = {
            "シューズ": ("shoes", "footwear"),
            "帽子": ("hat", "headwear"),
            "パンツ": ("pants", "pants"),
            "デニム": ("jeans", "pants"),
            "ジャケット": ("jacket", "outer"),
            "カットソー": ("cut-and-sew top", "top"),
            "バッグ": ("bag", "bag"),
            "ベルト": ("belt", "belt"),
            "ダウンベスト": ("down vest", "outer"),
            "カーディガン": ("cardigan", "outer"),
            "スウェット": ("sweatshirt", "top"),
            "パーカ": ("hoodie", "top"),
        }
        for label, (english, ours) in expected.items():
            with self.subTest(label=label):
                result = labels.map_label(label)
                self.assertEqual(
                    (result["english"], result["our_class"], result["kind"]),
                    (english, ours, "mapped"),
                )

    def test_watches_and_jewellery_are_known_but_have_no_class(self):
        for label, group in {
            "腕時計": "watch",
            "リング": "jewelry",
            "ブレスレット": "jewelry",
            "ピアス": "jewelry",
            "靴下": "hosiery",
            "手袋": "gloves",
        }.items():
            with self.subTest(label=label):
                result = labels.map_label(label)
                self.assertEqual(
                    (result["kind"], result["our_class"], result["group"]),
                    ("unsupported", None, group),
                )
                self.assertTrue(result["english"])

    def test_numbered_duplicates_use_the_base_label(self):
        self.assertEqual(labels.map_label("リング2")["group"], "jewelry")
        self.assertEqual(labels.map_label("ジャケット2")["our_class"], "outer")
        self.assertEqual(labels.map_label("カットソー2")["our_class"], "top")
        self.assertEqual(labels.map_label("ブレスレット2")["english"], "bracelet")

    def test_eyewear_is_marked_approximate(self):
        result = labels.map_label("眼鏡")
        self.assertEqual(
            (result["our_class"], result["ambiguous"]), ("sunglasses", True)
        )
        self.assertFalse(labels.map_label("パンツ")["ambiguous"])

    def test_overalls_map_to_pants_and_are_ambiguous(self):
        result = labels.map_label("オーバーオール")
        self.assertEqual(
            (result["english"], result["our_class"], result["ambiguous"]),
            ("overalls", "pants", True),
        )

    def test_scarf_and_polo_shirt_are_mapped(self):
        self.assertEqual(labels.map_label("スカーフ")["our_class"], "scarf/tie")
        self.assertEqual(labels.map_label("ポロシャツ")["our_class"], "top")

    def test_combined_eyewear_and_watch_is_unsupported_not_guessed(self):
        result = labels.map_label("アイウェア/腕時計")
        self.assertEqual((result["kind"], result["our_class"]), ("unsupported", None))

    def test_an_unseen_label_is_reported_not_guessed(self):
        result = labels.map_label("謎のアイテム")
        self.assertEqual(
            (result["kind"], result["our_class"], result["english"]),
            ("unknown", None, None),
        )

    def test_every_target_is_one_of_our_classes(self):
        targets = {
            entry["our_class"] for entry in labels.TABLE.values() if entry["our_class"]
        }
        self.assertLessEqual(targets, set(OUR_CLASSES))


class ApplyTest(unittest.TestCase):
    SNAPS: ClassVar[list] = [
        {
            "id": 1,
            "items": [
                {"category": "シューズ", "brand": "A"},
                {"category": "腕時計", "brand": "B"},
                {"category": "謎のアイテム", "brand": None},
            ],
        },
        {
            "id": 2,
            "items": [
                {"category": "ジャケット", "brand": "C"},
                {"category": "デニム", "brand": "D"},
                {"category": "パンツ2", "brand": "E"},
            ],
        },
    ]

    def run_apply(self):
        with TemporaryDirectory() as directory:
            source, target = (
                Path(directory) / "snaps.jsonl",
                Path(directory) / "mapped.jsonl",
            )
            source.write_text(
                "".join(
                    json.dumps(snap, ensure_ascii=False) + "\n" for snap in self.SNAPS
                )
            )
            summary = labels.apply(source, target)
            rows = [json.loads(line) for line in target.read_text().splitlines()]
        return summary, rows

    def test_each_snap_lists_the_classes_it_should_contain(self):
        _summary, rows = self.run_apply()
        self.assertEqual(rows[0]["our_classes"], ["footwear"])
        self.assertEqual(rows[1]["our_classes"], ["outer", "pants"])

    def test_summary_counts_mapped_unsupported_and_unknown(self):
        summary, _rows = self.run_apply()
        self.assertEqual(summary["items"], 6)
        self.assertEqual(summary["mapped"], 4)
        self.assertEqual(summary["unsupported"], {"watch": 1})
        self.assertEqual(summary["unknown"], {"謎のアイテム": 1})

    def test_original_fields_are_kept_on_each_item(self):
        _summary, rows = self.run_apply()
        self.assertEqual(rows[0]["items"][0]["brand"], "A")
        self.assertEqual(rows[0]["items"][1]["kind"], "unsupported")


if __name__ == "__main__":
    unittest.main()
