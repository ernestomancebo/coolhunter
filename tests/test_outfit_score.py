"""Outfit scoring: assignment outcomes per class, refusal on unfinished snaps, duplicates and the single-person check."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly")]
import outfit_score
import run


def garment(snap, n, cls):
    return {
        "garment_id": f"{snap}-{n}",
        "class": cls,
        "mask": f"masks/{snap}-{n}.png",
        "box": [0, 0, 1, 1],
    }


def pred(person, status="assigned"):
    return {"person": person, "status": status, "share": 1.0}


DATA = {
    "snaps": [
        {
            "snap": "1",
            "photo": "photos/1.jpg",
            "width": 10,
            "height": 10,
            "people": [
                {"index": 0, "box": [0, 0, 5, 10]},
                {"index": 1, "box": [5, 0, 10, 10]},
            ],
            "garments": [
                garment(1, 0, "top"),
                garment(1, 1, "top"),
                garment(1, 2, "pants"),
                garment(1, 3, "bag"),
                garment(1, 4, "bag"),
                garment(1, 5, "pants"),
            ],
        },
        {
            "snap": "2",
            "photo": "photos/2.jpg",
            "width": 10,
            "height": 10,
            "people": [{"index": 0, "box": [0, 0, 5, 10]}],
            "garments": [garment(2, 0, "top"), garment(2, 1, "top")],
        },
    ]
}
PREDICTIONS = {
    "1-0": pred(0),
    "1-1": pred(0),  # truth 0 / truth 1: correct, wrong person
    "1-2": pred(None, "unknown"),  # truth 1: missed
    "1-3": pred(None, "unknown"),  # truth nobody: correct abstain
    "1-4": pred(1),  # truth nobody: wrong
    "1-5": pred(1),  # unsure: not counted
    "2-0": pred(0),
    "2-1": pred(0, "duplicate"),  # owner kept 2-0 for person 0 -> kept is the owner's
}
ASSIGNMENTS = {
    "1-0": 0,
    "1-1": 1,
    "1-2": 1,
    "1-3": "nobody",
    "1-4": "nobody",
    "1-5": "unsure",
    "2-0": 0,
    "2-1": "nobody",
}


class ScoreTest(unittest.TestCase):
    def test_outcomes_per_class_and_overall(self):
        result = outfit_score.score(DATA, PREDICTIONS, ASSIGNMENTS)
        top = result["classes"]["top"]
        self.assertEqual(
            {
                k: top[k]
                for k in (
                    "n",
                    "correct",
                    "wrong",
                    "missed",
                    "abstain_correct",
                    "assigned_nobody",
                )
            },
            {
                "n": 4,
                "correct": 2,
                "wrong": 1,
                "missed": 0,
                "abstain_correct": 0,
                "assigned_nobody": 1,
            },
        )
        # 2-1 was a duplicate of person 0 (before dedupe it counts as assigned to 0) and the owner said nobody
        pants = result["classes"]["pants"]
        self.assertEqual((pants["n"], pants["missed"], pants["unsure"]), (1, 1, 1))
        bag = result["classes"]["bag"]
        self.assertEqual(
            (bag["n"], bag["abstain_correct"], bag["assigned_nobody"]), (2, 1, 1)
        )
        overall = result["all"]
        self.assertEqual(
            (
                overall["n"],
                overall["correct"],
                overall["wrong"],
                overall["missed"],
                overall["abstain_correct"],
                overall["assigned_nobody"],
                overall["unsure"],
            ),
            (7, 2, 1, 1, 1, 2, 1),
        )
        self.assertAlmostEqual(overall["wrong_rate"], 1 / 7)
        self.assertAlmostEqual(overall["correct_rate"], 2 / 7)
        self.assertAlmostEqual(
            overall["assigned_wrong_rate"], 3 / 5
        )  # wrong + assigned to nobody over every assigned

    def test_unsure_is_excluded_from_denominators(self):
        result = outfit_score.score(DATA, PREDICTIONS, ASSIGNMENTS)
        self.assertEqual(result["all"]["n"] + result["all"]["unsure"], 8)
        only_unsure = outfit_score.score(
            DATA, PREDICTIONS, {k: "unsure" for k in PREDICTIONS}
        )
        self.assertEqual(only_unsure["all"]["n"], 0)
        self.assertIsNone(only_unsure["all"]["wrong_rate"])

    def test_unfinished_snaps_are_refused_naming_garments(self):
        partial = dict(ASSIGNMENTS)
        del partial["1-3"]
        del partial["2-1"]
        with self.assertRaises(outfit_score.UnfinishedError) as caught:
            outfit_score.score(DATA, PREDICTIONS, partial)
        message = str(caught.exception)
        self.assertIn("1-3", message)
        self.assertIn("2-1", message)
        self.assertNotIn("1-0", message)

    def test_person_index_out_of_range_is_an_error(self):
        bad = dict(ASSIGNMENTS, **{"2-0": 1})
        with self.assertRaises(ValueError) as caught:
            outfit_score.score(DATA, PREDICTIONS, bad)
        self.assertIn("2-0", str(caught.exception))

    def test_duplicates_report_whether_the_kept_one_is_the_owners(self):
        result = outfit_score.score(DATA, PREDICTIONS, ASSIGNMENTS)
        self.assertEqual(
            result["duplicates"],
            {
                "flagged": 1,
                "groups": 1,
                "kept_is_owners": 1,
                "owner_kept_several": 0,
                "kept_wrong": 0,
                "none_assigned_to_person": 0,
            },
        )
        # the owner assigned the duplicate, not the kept one, to the person
        swapped = dict(ASSIGNMENTS, **{"2-0": "nobody", "2-1": 0})
        self.assertEqual(
            outfit_score.score(DATA, PREDICTIONS, swapped)["duplicates"]["kept_wrong"],
            1,
        )
        both = dict(ASSIGNMENTS, **{"2-1": 0})
        self.assertEqual(
            outfit_score.score(DATA, PREDICTIONS, both)["duplicates"][
                "owner_kept_several"
            ],
            1,
        )
        neither = dict(ASSIGNMENTS, **{"2-0": "nobody"})
        self.assertEqual(
            outfit_score.score(DATA, PREDICTIONS, neither)["duplicates"][
                "none_assigned_to_person"
            ],
            1,
        )

    def test_report_files(self):
        result = outfit_score.score(DATA, PREDICTIONS, ASSIGNMENTS)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "outfit.md"
            outfit_score.write_report(result, path)
            text = path.read_text()
            self.assertEqual(
                json.loads(path.with_suffix(".json").read_text())["all"]["n"], 7
            )
        for needle in ("| top |", "| all |", "wrong person", "duplicate", "unsure"):
            self.assertIn(needle, text)


class SplitPieceTest(unittest.TestCase):
    def test_pieces_are_counted_and_documented_in_the_report_header(self):
        predictions = {
            **PREDICTIONS,
            "1-5": {**pred(1), "split_from": "1-9"},
            "1-4": {**pred(1), "split_from": "1-9"},
        }
        result = outfit_score.score(DATA, predictions, ASSIGNMENTS)
        self.assertEqual(result["split_pieces"], 2)
        self.assertEqual(
            outfit_score.score(DATA, PREDICTIONS, ASSIGNMENTS)["split_pieces"], 0
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "outfit.md"
            outfit_score.write_report(result, path)
            self.assertIn(
                "pieces of masks split between people (2 pieces", path.read_text()
            )
            single = outfit_score.score_single(DATA, predictions)
            outfit_score.write_single_report(single, path)
            self.assertEqual(single["split_pieces"], 2)
            self.assertIn("individual garment", path.read_text())


class SingleTest(unittest.TestCase):
    DATA: ClassVar = {
        "snaps": [
            {
                "snap": "3",
                "photo": "photos/3.jpg",
                "width": 10,
                "height": 100,
                "people": [
                    {"index": 0, "box": [0, 40, 3, 60]},
                    {"index": 1, "box": [3, 0, 9, 90]},
                ],
                "garments": [
                    garment(3, 0, "top"),
                    garment(3, 1, "top"),
                    garment(3, 2, "bag"),
                    garment(3, 3, "top"),
                ],
            },
        ]
    }
    PREDICTIONS: ClassVar = {
        "3-0": pred(1),
        "3-1": pred(0),
        "3-2": pred(None, "unknown"),
        "3-3": pred(1, "duplicate"),
    }

    def test_prominent_is_the_tallest_box(self):
        self.assertEqual(
            outfit_score.prominent_person(self.DATA["snaps"][0]["people"]), 1
        )
        self.assertEqual(
            outfit_score.prominent_person(
                [{"index": 0, "box": [0, 0, 1, 5]}, {"index": 1, "box": [0, 0, 1, 5]}]
            ),
            0,
        )
        self.assertIsNone(outfit_score.prominent_person([]))

    def test_shares_per_class(self):
        result = outfit_score.score_single(self.DATA, self.PREDICTIONS)
        top = result["classes"]["top"]
        self.assertEqual(
            (top["n"], top["prominent"], top["other"], top["unknown"]), (3, 2, 1, 0)
        )
        self.assertAlmostEqual(top["other_rate"], 1 / 3)
        bag = result["classes"]["bag"]
        self.assertEqual((bag["n"], bag["unknown"]), (1, 1))
        self.assertEqual(result["all"]["n"], 4)
        self.assertAlmostEqual(result["all"]["prominent_rate"], 2 / 4)

    def test_no_person_counts_as_unknown(self):
        data = {
            "snaps": [
                {
                    "snap": "4",
                    "photo": "p",
                    "width": 1,
                    "height": 1,
                    "people": [],
                    "garments": [garment(4, 0, "top")],
                }
            ]
        }
        result = outfit_score.score_single(data, {"4-0": pred(None, "unknown")})
        self.assertEqual(result["all"]["unknown"], 1)

    def test_report_files(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "outfit-single.md"
            outfit_score.write_single_report(
                outfit_score.score_single(self.DATA, self.PREDICTIONS), path
            )
            self.assertIn("| top |", path.read_text())
            self.assertTrue(path.with_suffix(".json").is_file())


class CommandLineTest(unittest.TestCase):
    def test_defaults(self):
        args = run.parse_args(run.build_parser(), ["outfit-score"])
        self.assertFalse(args.single)
        self.assertEqual(args.dir, Path("ml/datasets/embedder-eval-outfit"))
        self.assertEqual(args.out, ROOT / "outfit_assembly/results/outfit.md")
        single = run.parse_args(run.build_parser(), ["outfit-score", "--single"])
        self.assertEqual(single.dir, Path("ml/datasets/embedder-eval-outfit-single"))
        self.assertEqual(single.out, ROOT / "outfit_assembly/results/outfit-single.md")

    def test_unfinished_is_a_clear_exit(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "data.json").write_text(json.dumps(DATA))
            (folder / "predictions.json").write_text(json.dumps(PREDICTIONS))
            (folder / "assignments.json").write_text(json.dumps({"1-0": 0}))
            with self.assertRaises(SystemExit) as caught:
                run.main(
                    [
                        "outfit-score",
                        "--dir",
                        str(folder),
                        "--out",
                        str(folder / "o.md"),
                    ]
                )
            self.assertIn("1-1", str(caught.exception))

    def test_run_writes_the_report(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "data.json").write_text(json.dumps(DATA))
            (folder / "predictions.json").write_text(json.dumps(PREDICTIONS))
            (folder / "assignments.json").write_text(json.dumps(ASSIGNMENTS))
            with contextlib.redirect_stdout(io.StringIO()):
                run.main(
                    [
                        "outfit-score",
                        "--dir",
                        str(folder),
                        "--out",
                        str(folder / "o.md"),
                    ]
                )
            self.assertTrue((folder / "o.md").is_file())
            self.assertTrue((folder / "o.json").is_file())
            with contextlib.redirect_stdout(io.StringIO()):
                run.main(
                    [
                        "outfit-score",
                        "--single",
                        "--dir",
                        str(folder),
                        "--out",
                        str(folder / "s.md"),
                    ]
                )
            self.assertTrue((folder / "s.json").is_file())


if __name__ == "__main__":
    unittest.main()
