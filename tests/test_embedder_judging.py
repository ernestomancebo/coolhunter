"""Blind outfit sheets and scoring for the embedder evaluation."""

import csv
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import judging

MODELS = ["dinov2", "clip", "siglip"]


def write_image(path, size=(80, 120), color=(200, 30, 30)):
    Image.new("RGB", size, color).save(path)
    return path


def read_rows(out):
    with (out / "judgments.csv").open(newline="") as handle:
        return list(csv.DictReader(handle))


class Fixture:
    def __init__(self, root, n_photos=4, models=MODELS):
        root = Path(root)
        self.out = root / "out"
        self.photos = []
        for i in range(n_photos):
            (root / f"p{i}").mkdir()
            self.photos.append(write_image(root / f"p{i}" / "main.jpg", (90, 150)))
        self.catalog = write_image(root / "cat.jpg", (50, 100), (30, 200, 30))
        self.retrieved = {
            str(photo): {
                model: {"top": self.catalog, "pants": self.catalog} for model in models
            }
            for photo in self.photos
        }


class BuildSheetsTest(unittest.TestCase):
    def test_key_is_a_permutation_per_photo_and_files_exist(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            key = judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            self.assertEqual(len(key), 4 * 3)
            for n in range(1, 5):
                self.assertEqual(
                    sorted(key[f"{n}_{letter}"] for letter in "ABC"), sorted(MODELS)
                )
                for letter in "ABC":
                    self.assertTrue((fx.out / f"sheet_{n}_{letter}.jpg").exists())
            self.assertEqual(json.loads((fx.out / "key.json").read_text()), key)

    def test_same_seed_same_key_other_seed_differs(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=8)
            first = judging.build_sheets(fx.photos, fx.retrieved, fx.out / "a", seed=1)
            again = judging.build_sheets(fx.photos, fx.retrieved, fx.out / "b", seed=1)
            other = judging.build_sheets(fx.photos, fx.retrieved, fx.out / "c", seed=2)
            self.assertEqual(first, again)
            self.assertNotEqual(first, other)

    def test_no_model_name_in_file_names_or_template(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            for path in fx.out.iterdir():
                if path.name == "key.json":
                    continue
                for model in MODELS:
                    self.assertNotIn(model, path.name)
            self.assertNotIn("dinov2", (fx.out / "judgments.csv").read_text())

    def test_sheet_layout(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=1)
            judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            with Image.open(fx.out / "sheet_1_A.jpg") as sheet:
                self.assertEqual(sheet.format, "JPEG")
                self.assertEqual(sheet.height, 600)
                self.assertEqual(sheet.width, 360 + 2 * 200)

    def test_empty_slot_renders_and_is_not_rated(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=1, models=["a", "b"])
            fx.retrieved[str(fx.photos[0])]["a"] = {"top": fx.catalog, "bag": None}
            fx.retrieved[str(fx.photos[0])]["b"] = {
                "top": fx.catalog,
                "bag": fx.catalog,
            }
            key = judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            sheet_a = next(sheet for sheet, model in key.items() if model == "a")
            with Image.open(fx.out / f"sheet_{sheet_a}.jpg") as sheet:
                self.assertEqual(sheet.width, 360 + 2 * 200)
            rows = read_rows(fx.out)
            slots = [row["slot"] for row in rows if row["sheet"] == sheet_a]
            self.assertEqual(slots, ["outfit", "top"])

    def test_nothing_found_gives_no_tiles_but_an_outfit_row(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=1, models=["a", "b"])
            fx.retrieved[str(fx.photos[0])]["a"] = {}
            key = judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            sheet_a = next(sheet for sheet, model in key.items() if model == "a")
            with Image.open(fx.out / f"sheet_{sheet_a}.jpg") as sheet:
                self.assertEqual(sheet.height, 600)
                self.assertEqual(sheet.width, 360)
            rows = read_rows(fx.out)
            self.assertEqual(
                [row["slot"] for row in rows if row["sheet"] == sheet_a], ["outfit"]
            )

    def test_template_header_and_blank_ratings(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=2, models=["a", "b"])
            judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            lines = (fx.out / "judgments.csv").read_text().splitlines()
            self.assertEqual(lines[0], "sheet,slot,rating")
            self.assertEqual(len(lines), 1 + 4 * 3)
            rows = read_rows(fx.out)
            self.assertTrue(all(row["rating"] == "" for row in rows))

    def test_photos_with_the_same_file_name_are_kept_apart(self):
        with TemporaryDirectory() as tmp:
            fx = Fixture(tmp, n_photos=2, models=["a", "b"])
            fx.retrieved[str(fx.photos[1])]["a"] = {}
            fx.retrieved[str(fx.photos[1])]["b"] = {}
            key = judging.build_sheets(fx.photos, fx.retrieved, fx.out)
            rows = read_rows(fx.out)
            self.assertEqual(len([r for r in rows if r["sheet"].startswith("2_")]), 2)
            self.assertEqual(len(key), 4)


class ScoreTest(unittest.TestCase):
    KEY = MappingProxyType(
        {"1_A": "x", "1_B": "y", "2_A": "y", "2_B": "x", "3_A": "x", "3_B": "y"}
    )

    def write(self, tmp, rows):
        path = Path(tmp) / "j.csv"
        lines = ["sheet,slot,rating"] + [",".join(row) for row in rows]
        path.write_text("\n".join(lines) + "\n")
        return path

    def test_means_and_win_rate_with_ties_half(self):
        rows = [
            ("1_A", "outfit", "2"),
            ("1_A", "top", "1"),
            ("1_A", "pants", "2"),
            ("1_B", "outfit", "1"),
            ("1_B", "top", "0"),
            ("2_A", "outfit", "1"),
            ("2_B", "outfit", "1"),
            ("3_A", "outfit", "0"),
            ("3_B", "outfit", "2"),
        ]
        with TemporaryDirectory() as tmp:
            result = judging.score(self.write(tmp, rows), self.KEY)
        self.assertAlmostEqual(result["mean_outfit"]["x"], 1.0)
        self.assertAlmostEqual(result["mean_slot"]["x"], 1.5)
        self.assertAlmostEqual(result["mean_slot"]["y"], 0.0)
        # photo 1: x beats y (x=1_A:2 vs y=1_B:1); photo 2: x=2_B:1 vs y=2_A:1 tie; photo 3: x=3_A:0 vs y=3_B:2 loses
        self.assertEqual(result["win_rate"], {"x|y": (1 + 0.5 + 0) / 3})

    def test_blank_ratings_ignored_and_photos_skipped(self):
        rows = [
            ("1_A", "outfit", "2"),
            ("1_B", "outfit", ""),
            ("2_A", "outfit", "1"),
            ("2_B", "outfit", "0"),
            ("2_A", "top", ""),
        ]
        with TemporaryDirectory() as tmp:
            result = judging.score(self.write(tmp, rows), self.KEY)
        self.assertEqual(result["win_rate"], {"x|y": 0.0})
        self.assertEqual(result["mean_outfit"]["y"], 1.0)
        self.assertIsNone(result["mean_slot"]["x"])

    def test_no_comparable_photo_gives_none(self):
        with TemporaryDirectory() as tmp:
            result = judging.score(self.write(tmp, [("1_A", "outfit", "2")]), self.KEY)
        self.assertIsNone(result["win_rate"]["x|y"])
        self.assertIsNone(result["mean_outfit"]["y"])

    def test_pairs_are_sorted_and_cover_all_models(self):
        key = {"1_A": "zeta", "1_B": "alpha", "1_C": "mid"}
        rows = [("1_A", "outfit", "2"), ("1_B", "outfit", "1"), ("1_C", "outfit", "0")]
        with TemporaryDirectory() as tmp:
            result = judging.score(self.write(tmp, rows), key)
        self.assertEqual(
            result["win_rate"], {"alpha|mid": 1.0, "alpha|zeta": 0.0, "mid|zeta": 0.0}
        )

    def test_unknown_sheet_or_bad_rating_raises(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                judging.score(self.write(tmp, [("9_A", "outfit", "1")]), self.KEY)
            for bad in ("3", "-1", "1.5", "x"):
                with self.assertRaises(ValueError):
                    judging.score(self.write(tmp, [("1_A", "outfit", bad)]), self.KEY)

    def raw(self, tmp, text, encoding="utf-8"):
        path = Path(tmp) / "raw.csv"
        path.write_bytes(text.encode(encoding))
        return path

    def test_excel_bom_is_accepted(self):
        with TemporaryDirectory() as tmp:
            path = self.raw(tmp, "sheet,slot,rating\n1_A,outfit,2\n", "utf-8-sig")
            self.assertEqual(judging.score(path, self.KEY)["mean_outfit"]["x"], 2.0)

    def test_semicolon_and_tab_delimiters_are_detected(self):
        with TemporaryDirectory() as tmp:
            for sep in (";", "\t"):
                path = self.raw(
                    tmp,
                    f"sheet{sep}slot{sep}rating\n1_A{sep}outfit{sep}1\n1_A{sep}top{sep}2\n",
                )
                result = judging.score(path, self.KEY)
                self.assertEqual(result["mean_outfit"]["x"], 1.0)
                self.assertEqual(result["mean_slot"]["x"], 2.0)

    def test_missing_column_names_the_columns_found(self):
        with TemporaryDirectory() as tmp:
            path = self.raw(tmp, "sheet,slot,score\n1_A,outfit,2\n")
            with self.assertRaisesRegex(
                ValueError, r"rating.*sheet.*slot.*score|score.*rating"
            ):
                judging.score(path, self.KEY)

    def test_repeated_slot_or_outfit_row_names_both_lines(self):
        with TemporaryDirectory() as tmp:
            for slot in ("top", "outfit"):
                path = self.raw(
                    tmp,
                    f"sheet,slot,rating\n1_A,{slot},1\n1_B,{slot},1\n1_A,{slot},2\n",
                )
                with self.assertRaisesRegex(ValueError, "line 4.*line 2"):
                    judging.score(path, self.KEY)


if __name__ == "__main__":
    unittest.main()
