"""Attribute labels from the Myntra style JSONs: normalisation tables, applicability, grouping and the split."""

import json
import random
import sys
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "attributes")]
import attribute_labels as al


def style(
    pid,
    article_type="Tshirts",
    name="Brand Men Navy Blue Tshirt",
    colour="Navy Blue",
    **attrs,
):
    return {
        "id": pid,
        "articleType": {"id": 1, "typeName": article_type},
        "productDisplayName": name,
        "baseColour": colour,
        "articleAttributes": attrs,
    }


def write_root(root, styles, images=(), broken=()):
    base = Path(root) / "fashion-dataset"
    (base / "styles").mkdir(parents=True)
    (base / "images").mkdir()
    for data in styles:
        (base / "styles" / f"{data['id']}.json").write_text(
            json.dumps({"meta": {}, "data": data})
        )
    for pid in images:
        (base / "images" / f"{pid}.jpg").write_bytes(b"x")
    for pid in broken:
        (base / "styles" / f"{pid}.json").write_text("{not json")
    return root


class Missing(unittest.TestCase):
    def test_na_and_blank_are_missing(self):
        for raw in (None, "", "  ", "NA", "na", " N/A ", "-"):
            self.assertTrue(al.is_missing(raw), raw)

    def test_real_values_are_not_missing(self):
        self.assertFalse(al.is_missing("Solid"))


class Colour(unittest.TestCase):
    def test_families(self):
        self.assertEqual(al.colour_family("Navy Blue"), "navy")
        self.assertEqual(al.colour_family("Off White"), "white")
        self.assertEqual(al.colour_family("Cream"), "white")
        self.assertEqual(al.colour_family("Grey Melange"), "grey")
        self.assertEqual(al.colour_family("Maroon"), "red")
        self.assertEqual(al.colour_family("Olive"), "green")
        self.assertEqual(al.colour_family("Mustard"), "yellow")
        self.assertEqual(al.colour_family("Khaki"), "beige")
        self.assertEqual(al.colour_family("Gold"), "metallic")
        self.assertEqual(al.colour_family(" black "), "black")

    def test_missing_and_unknown_are_unlabelled(self):
        self.assertIsNone(al.colour_family("NA"))
        self.assertIsNone(al.colour_family(None))
        self.assertIsNone(al.colour_family("Chartreuse"))

    def test_table_is_small_and_closed(self):
        self.assertLessEqual(len(set(al.COLOUR_FAMILIES.values())), 16)
        self.assertEqual(set(al.COLOUR_FAMILIES.values()), set(al.COLOUR_FAMILY_NAMES))
        self.assertNotIn("na", al.COLOUR_FAMILIES)

    def test_every_raw_colour_seen_in_the_catalog_has_a_family(self):
        seen = [
            "Black",
            "White",
            "Blue",
            "Brown",
            "Grey",
            "Red",
            "Green",
            "Pink",
            "Navy Blue",
            "Purple",
            "Silver",
            "Yellow",
            "Beige",
            "Gold",
            "Maroon",
            "Orange",
            "Olive",
            "Multi",
            "Cream",
            "Steel",
            "Charcoal",
            "Peach",
            "Off White",
            "Skin",
            "Lavender",
            "Grey Melange",
            "Khaki",
            "Magenta",
            "Teal",
            "Tan",
            "Mustard",
            "Bronze",
            "Copper",
            "Turquoise Blue",
            "Rust",
            "Burgundy",
            "Metallic",
            "Coffee Brown",
            "Mauve",
            "Rose",
            "Nude",
            "Sea Green",
            "Mushroom Brown",
            "Taupe",
            "Lime Green",
            "Fluorescent Green",
        ]
        self.assertEqual([c for c in seen if al.colour_family(c) is None], [])


class Normalise(unittest.TestCase):
    def test_pattern_synonyms(self):
        self.assertEqual(al.normalise("Printed", al.PATTERN), "printed")
        self.assertEqual(al.normalise("Self Design", al.PATTERN), "other")
        self.assertEqual(al.normalise("Woven Design", al.PATTERN), "other")
        self.assertEqual(al.normalise("Checked", al.PATTERN), "checked")

    def test_sleeve_synonyms(self):
        self.assertEqual(al.normalise("Sleeveless", al.SLEEVE_LENGTH), "sleeveless")
        self.assertEqual(al.normalise("No Sleeves", al.SLEEVE_LENGTH), "sleeveless")
        self.assertEqual(
            al.normalise("Three-Quarter Sleeves", al.SLEEVE_LENGTH), "three_quarter"
        )

    def test_neck_and_collar(self):
        self.assertEqual(al.normalise("Scoop Neck", al.NECK), "round")
        self.assertEqual(al.normalise("Polo Collar", al.NECK), "collar")
        self.assertEqual(al.normalise("Spread Collar", al.NECK), "collar")
        self.assertEqual(al.normalise("Strapless", al.NECK), "bare_shoulder")

    def test_fit_and_length(self):
        self.assertEqual(al.normalise("Super Skinny Fit", al.FIT), "slim")
        self.assertEqual(al.normalise("Bootcut", al.FIT), "regular")
        self.assertEqual(al.normalise("Relaxed Fit", al.FIT), "loose")
        self.assertEqual(al.normalise("Above Knee", al.LENGTH), "mini")
        self.assertEqual(al.normalise("Ankle Length", al.LENGTH), "maxi")

    def test_na_and_unknown_never_become_a_class(self):
        for table in (al.PATTERN, al.SLEEVE_LENGTH, al.NECK, al.FIT, al.LENGTH):
            self.assertIsNone(al.normalise("NA", table))
            self.assertIsNone(al.normalise("Something New", table))
            self.assertNotIn(None, table.values())
            self.assertFalse({"na", "unknown", ""} & set(table.values()))


class LabelRecord(unittest.TestCase):
    def test_top_with_everything(self):
        rec = al.label_record(
            style(
                1,
                Pattern="Striped",
                **{
                    "Sleeve Length": "Short Sleeves",
                    "Neck": "V-Neck",
                    "Fit": "Slim Fit",
                },
            )
        )
        self.assertEqual(rec["id"], 1)
        self.assertEqual(rec["article_type"], "Tshirts")
        self.assertEqual(rec["our_class"], "top")
        self.assertEqual(rec["colour"], "navy")
        self.assertEqual(rec["pattern"], "striped")
        self.assertEqual(rec["sleeve_length"], "short")
        self.assertEqual(rec["neck"], "v")
        self.assertIsNone(rec["fit"])  # fit is in scope for pants only
        self.assertIsNone(rec["length"])
        self.assertEqual(rec["raw"]["fit"], "Slim Fit")
        self.assertIn(rec["split"], ("train", "val", "test"))

    def test_shirt_neck_falls_back_to_collar(self):
        rec = al.label_record(
            style(2, "Shirts", "X Men Blue Shirt", "Blue", Collar="Spread Collar")
        )
        self.assertEqual(rec["neck"], "collar")
        self.assertEqual(rec["raw"]["neck"], "Spread Collar")
        rec = al.label_record(
            style(
                3,
                "Shirts",
                "X Men Blue Shirt",
                "Blue",
                Neck="NA",
                Collar="Button-Down Collar",
            )
        )
        self.assertEqual(rec["neck"], "collar")

    def test_not_applicable_attribute_is_dropped(self):
        rec = al.label_record(
            style(
                4,
                "Heels",
                "Catwalk Women Black Heels",
                "Black",
                Fit="Skinny Fit",
                Pattern="Solid",
            )
        )
        self.assertEqual(rec["our_class"], "footwear")
        self.assertEqual(rec["colour"], "black")
        self.assertIsNone(rec["fit"])
        self.assertIsNone(rec["pattern"])
        self.assertEqual(rec["raw"]["fit"], "Skinny Fit")

    def test_pants_fit_and_dress_length(self):
        self.assertEqual(
            al.label_record(
                style(5, "Jeans", "L Men Blue Jeans", "Blue", Fit="Skinny Fit")
            )["fit"],
            "slim",
        )
        rec = al.label_record(
            style(6, "Dresses", "M Women Red Dress", "Red", Length="Maxi")
        )
        self.assertEqual(rec["length"], "maxi")

    def test_missing_values_are_none(self):
        rec = al.label_record(style(7, colour="NA", Pattern="NA"))
        self.assertIsNone(rec["colour"])
        self.assertIsNone(rec["pattern"])
        self.assertIsNone(rec["raw"]["pattern"])
        rec = al.label_record(
            {"id": 8, "articleType": "Tshirts", "productDisplayName": "A"}
        )
        self.assertEqual(rec["our_class"], "top")
        self.assertIsNone(rec["colour"])
        self.assertIsNone(rec["neck"])

    def test_unmapped_type_has_no_class_and_no_attributes(self):
        rec = al.label_record(
            style(9, "Watches", "Q Men Black Dial Watch", "Black", Pattern="Solid")
        )
        self.assertIsNone(rec["our_class"])
        self.assertIsNone(rec["pattern"])

    def test_every_attribute_has_an_applicability_entry(self):
        self.assertEqual(set(al.APPLIES), {"colour", *al.ATTRIBUTES})
        self.assertEqual(al.APPLIES["colour"], set(al.CLASSES))
        for classes in al.APPLIES.values():
            self.assertLessEqual(classes, set(al.CLASSES))


class Grouping(unittest.TestCase):
    def test_stem_drops_colour_words_and_case(self):
        self.assertEqual(
            al.name_stem("Turtle Check Men Navy Blue Shirt"), "turtle check men shirt"
        )
        self.assertEqual(
            al.name_stem("  turtle check MEN  white shirt"), "turtle check men shirt"
        )

    def test_colour_variants_share_a_group(self):
        a = al.group_key("Shirts", "Turtle Check Men Navy Blue Shirt")
        b = al.group_key("Shirts", "Turtle Check Men White Shirt")
        self.assertEqual(a, b)
        self.assertNotEqual(a, al.group_key("Tshirts", "Turtle Check Men White Shirt"))
        self.assertNotEqual(a, al.group_key("Shirts", "Turtle Stripe Men White Shirt"))


class Split(unittest.TestCase):
    def rows(self):
        rows = []
        for g in range(300):
            for k in range(1 + g % 4):
                rows.append((f"type|product {g}", f"{g}-{k}"))
        return rows

    def test_whole_groups_land_in_one_split(self):
        splits = defaultdict(set)
        for group, _ in self.rows():
            splits[group].add(al.split_for(group))
        self.assertTrue(all(len(s) == 1 for s in splits.values()))

    def test_stable_under_reordering(self):
        rows = self.rows()
        first = {item: al.split_for(group) for group, item in rows}
        random.Random(3).shuffle(rows)
        self.assertEqual(first, {item: al.split_for(group) for group, item in rows})

    def test_records_of_a_group_share_a_split_through_label_record(self):
        names = [
            "Turtle Check Men Navy Blue Shirt",
            "Turtle Check Men White Shirt",
            "Turtle Check Men Red Shirt",
        ]
        recs = [
            al.label_record(style(i, "Shirts", n, "Blue")) for i, n in enumerate(names)
        ]
        self.assertEqual(len({r["group"] for r in recs}), 1)
        self.assertEqual(len({r["split"] for r in recs}), 1)

    def test_shares_are_near_70_15_15(self):
        counts = Counter(al.split_for(f"g{i}") for i in range(20000))
        self.assertAlmostEqual(counts["train"] / 20000, 0.70, delta=0.015)
        self.assertAlmostEqual(counts["val"] / 20000, 0.15, delta=0.015)
        self.assertAlmostEqual(counts["test"] / 20000, 0.15, delta=0.015)

    def test_seed_is_a_fixed_constant_and_changes_the_assignment(self):
        self.assertIsInstance(al.SPLIT_SEED, str)
        a = [al.split_for(f"g{i}") for i in range(200)]
        b = [al.split_for(f"g{i}", seed="other") for i in range(200)]
        self.assertNotEqual(a, b)


class Build(unittest.TestCase):
    def test_reads_every_style_and_counts_broken_ones(self):
        with TemporaryDirectory() as tmp:
            write_root(
                tmp,
                [
                    style(1, Pattern="Solid"),
                    style(2, "Jeans", "L Men Blue Jeans", "Blue"),
                    style(3, "Watches", "Q Men Watch", "Black", Fabric="Steel"),
                ],
                images=(1, 3),
                broken=(4,),
            )
            records, stats = al.build_labels(tmp)
        self.assertEqual([r["id"] for r in records], [1, 2, 3])
        self.assertEqual([r["has_image"] for r in records], [True, False, True])
        self.assertEqual(stats["styles"], 4)
        self.assertEqual(stats["unreadable"], 1)
        self.assertEqual(stats["candidates"]["top"]["Pattern"], 1)
        self.assertEqual(stats["class_items"]["top"], 1)

    def test_cli_writes_jsonl_and_report(self):
        with TemporaryDirectory() as tmp:
            styles = [
                style(
                    i,
                    Pattern=["Solid", "Striped", "NA"][i % 3],
                    **{"Sleeve Length": "Short Sleeves"},
                )
                for i in range(1, 31)
            ]
            styles.append(
                style(
                    99,
                    "Shirts",
                    "Turtle Check Men White Shirt",
                    "Off White",
                    Collar="Spread Collar",
                )
            )
            write_root(tmp, styles)
            out = Path(tmp) / "out/labels.jsonl"
            report = Path(tmp) / "res/label-stats.md"
            al.main(["--root", tmp, "--out", str(out), "--report", str(report)])
            lines = [json.loads(line) for line in out.read_text().splitlines()]
            text = report.read_text()
        self.assertEqual(len(lines), 31)
        self.assertEqual(
            {
                "id",
                "article_type",
                "our_class",
                "colour",
                "pattern",
                "sleeve_length",
                "neck",
                "fit",
                "length",
                "group",
                "split",
                "has_image",
                "raw",
            },
            set(lines[0]),
        )
        for heading in (
            "## Splits",
            "## Colour families",
            "## pattern",
            "## sleeve_length",
            "## neck",
            "## Dropped candidates",
        ):
            self.assertIn(heading, text)
        self.assertIn(
            "| top | 31 | 20 | 64.5% |", text
        )  # pattern: 10 NA and the shirt are unlabelled


class Report(unittest.TestCase):
    def test_majority_share_and_split_sizes(self):
        recs = [
            al.label_record(style(i, Pattern="Solid" if i < 8 else "Printed"))
            for i in range(10)
        ]
        text = al.report(
            recs,
            {
                "styles": 10,
                "unreadable": 0,
                "candidates": {},
                "class_items": {"top": 10},
            },
        )
        self.assertIn("| top | 10 | 10 | 100.0% | 2 | 2 | solid | 80.0% |", text)
        self.assertIn("solid 8, printed 2", text)


if __name__ == "__main__":
    unittest.main()
