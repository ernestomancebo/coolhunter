"""presence-score on a small hand-computed example: counts, unsure people, undetected garments, the paired comparison."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly"), str(ROOT / "oceans_snaps")]
import presence_score
import run


def person(index):
    return {"index": index, "box": [0, 0, 1, 1], "mask": f"masks/x-person{index}.png"}


DATA = {"classes": ["bag", "belt", "footwear", "outer", "dress", "sunglasses", "pants", "top", "shorts", "skirt", "headwear",
                    "scarf/tie"],
        "snaps": [{"snap": "1", "photo": "photos/1.jpg", "width": 1, "height": 1, "people": [person(0), person(1)]},
                  {"snap": "2", "photo": "photos/2.jpg", "width": 1, "height": 1, "people": [person(0), person(1)]}]}
PREDICTIONS = {
    "1": {"whole": {"0": ["footwear", "top"], "1": ["bag"]}, "person_first": {"0": ["pants", "top"], "1": []}},
    "2": {"whole": {"0": ["dress"], "1": ["top"]}, "person_first": {"0": ["bag", "dress", "footwear"], "1": []}},
}


def entry(classes, confirmed=False, unsure=False):
    return {"classes": classes, "confirmed": confirmed, "unsure": unsure}


LABELS = {
    "1": {"people": {"0": entry(["top", "pants"]), "1": entry(["bag"])}, "undetected": {"classes": [], "confirmed": True}},
    "2": {"people": {"0": entry(["dress", "footwear"]), "1": entry(["top"], unsure=True)},
          "undetected": {"classes": ["sunglasses"], "confirmed": True}},
}
# Whole: snap 1 tp 2 (top, bag) fp 1 (footwear) fn 1 (pants); snap 2 tp 1 (dress) fn 2 (footwear, undetected sunglasses).
# Person-first: snap 1 tp 2 (top, pants) fn 1 (bag); snap 2 tp 2 (dress, footwear) fp 1 (bag) fn 1 (sunglasses).
# The unsure person 1 of snap 2 is left out for both.


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.result = presence_score.score(DATA, PREDICTIONS, LABELS)

    def cell(self, strategy, name):
        return self.result["strategies"][strategy]["classes"][name]

    def test_micro_counts_and_f1(self):
        a = self.result["strategies"]["whole"]["micro"]
        b = self.result["strategies"]["person_first"]["micro"]
        self.assertEqual((a["tp"], a["fp"], a["fn"]), (3, 1, 3))
        self.assertEqual((b["tp"], b["fp"], b["fn"]), (4, 1, 2))
        self.assertAlmostEqual(a["f1"], 0.6)
        self.assertAlmostEqual(a["precision"], 0.75)
        self.assertAlmostEqual(a["recall"], 0.5)
        self.assertAlmostEqual(b["f1"], 8 / 11)

    def test_per_class_counts(self):
        footwear = self.cell("whole", "footwear")
        self.assertEqual((footwear["tp"], footwear["fp"], footwear["fn"]), (0, 1, 1))
        self.assertEqual((footwear["precision"], footwear["recall"], footwear["f1"]), (0.0, 0.0, 0.0))
        bag = self.cell("person_first", "bag")
        self.assertEqual((bag["tp"], bag["fp"], bag["fn"]), (0, 1, 1))
        pants = self.cell("person_first", "pants")
        self.assertEqual((pants["tp"], pants["fn"], pants["recall"], pants["precision"]), (1, 0, 1.0, 1.0))
        top = self.cell("whole", "top")  # the unsure person's top does not count anywhere
        self.assertEqual((top["tp"], top["fp"], top["fn"]), (1, 0, 0))

    def test_undefined_rates_are_none(self):
        belt = self.cell("whole", "belt")
        self.assertEqual((belt["tp"], belt["fp"], belt["fn"], belt["support"]), (0, 0, 0, 0))
        self.assertEqual((belt["precision"], belt["recall"], belt["f1"]), (None, None, None))

    def test_undetected_classes_are_false_negatives_for_both_and_reported_apart(self):
        for strategy in ("whole", "person_first"):
            sunglasses = self.cell(strategy, "sunglasses")
            self.assertEqual((sunglasses["tp"], sunglasses["fp"], sunglasses["fn"]), (0, 0, 1))
            self.assertEqual(sunglasses["fn_undetected"], 1)
        self.assertEqual(self.result["missed_undetected"], {"total": 1, "by_class": {"sunglasses": 1}})

    def test_unsure_people_are_counted_apart_and_left_out(self):
        self.assertEqual(self.result["unsure_people"], 1)
        self.assertEqual(self.result["people_scored"], 3)

    def test_small_sample_marker_under_ten_labelled_pairs(self):
        self.assertEqual(presence_score.SMALL_SAMPLE, 10)
        self.assertTrue(self.cell("whole", "top")["small_sample"])
        self.assertEqual(self.cell("whole", "top")["support"], 1)

    def test_paired_comparison(self):
        paired = self.result["paired"]
        by_snap = {s["snap"]: s for s in paired["snaps"]}
        self.assertAlmostEqual(by_snap["1"]["whole_f1"], 4 / 6)
        self.assertAlmostEqual(by_snap["1"]["person_first_f1"], 0.8)
        self.assertAlmostEqual(by_snap["1"]["difference"], 0.8 - 4 / 6)
        self.assertAlmostEqual(by_snap["2"]["whole_f1"], 0.5)
        self.assertAlmostEqual(by_snap["2"]["person_first_f1"], 4 / 6)
        self.assertEqual((by_snap["1"]["winner"], by_snap["2"]["winner"]), ("person_first", "person_first"))
        self.assertEqual((paired["person_first_wins"], paired["whole_wins"], paired["ties"]), (2, 0, 0))
        self.assertAlmostEqual(paired["mean_difference"], ((0.8 - 4 / 6) + (4 / 6 - 0.5)) / 2)

    def test_ties_and_a_snap_with_nothing_to_score(self):
        data = {"classes": DATA["classes"], "snaps": [{**DATA["snaps"][0], "people": [person(0)]},
                                                      {**DATA["snaps"][0], "snap": "3", "people": [person(0)]},
                                                      {**DATA["snaps"][0], "snap": "4", "people": [person(0)]}]}
        predictions = {"1": {"whole": {"0": ["top"]}, "person_first": {"0": ["top"]}},
                       "3": {"whole": {"0": ["top"]}, "person_first": {"0": []}},
                       "4": {"whole": {"0": []}, "person_first": {"0": []}}}
        labels = {s: {"people": {"0": entry(["top"] if s != "4" else [], confirmed=True)},
                      "undetected": {"classes": [], "confirmed": True}} for s in ("1", "3", "4")}
        paired = presence_score.score(data, predictions, labels)["paired"]
        by_snap = {s["snap"]: s for s in paired["snaps"]}
        self.assertEqual(by_snap["1"]["winner"], "tie")
        self.assertEqual(by_snap["3"]["winner"], "whole")  # whole finds the top, person-first misses it
        self.assertEqual(by_snap["4"]["winner"], "tie")  # nothing worn, nothing assigned: both perfect
        self.assertEqual((paired["person_first_wins"], paired["whole_wins"], paired["ties"]), (0, 1, 2))
        self.assertAlmostEqual(paired["mean_difference"], -1 / 3)

    def test_a_person_missing_from_the_predictions_predicts_nothing(self):
        predictions = {**PREDICTIONS, "1": {"whole": {"0": ["top", "pants"]}, "person_first": {"0": ["top", "pants"]}}}
        micro = presence_score.score(DATA, predictions, LABELS)["strategies"]["whole"]["micro"]
        self.assertEqual((micro["tp"], micro["fp"], micro["fn"]), (3, 0, 3))  # pants found, bag of person 1 missed


class UnfinishedTest(unittest.TestCase):
    def test_names_every_unfinished_snap_person_and_undetected(self):
        labels = {"1": {"people": {"0": entry(["top"])}, "undetected": {"classes": [], "confirmed": False}}}
        with self.assertRaises(presence_score.UnfinishedError) as caught:
            presence_score.score(DATA, PREDICTIONS, labels)
        message = str(caught.exception)
        for needle in ("snap 1 person 1", "snap 1 not detected", "snap 2 person 0", "snap 2 person 1", "snap 2 not detected"):
            self.assertIn(needle, message)
        self.assertNotIn("snap 1 person 0", message)

    def test_finished_means_confirmed_or_a_class_or_unsure(self):
        labels = json.loads(json.dumps(LABELS))
        self.assertEqual(presence_score.unfinished(DATA, labels), [])
        labels["1"]["people"]["1"] = entry([])  # nothing ticked and not confirmed
        self.assertEqual(presence_score.unfinished(DATA, labels), ["snap 1 person 1"])
        labels["1"]["people"]["1"] = entry([], confirmed=True)
        self.assertEqual(presence_score.unfinished(DATA, labels), [])
        labels["1"]["people"]["1"] = entry([], unsure=True)
        self.assertEqual(presence_score.unfinished(DATA, labels), [])


class ReportTest(unittest.TestCase):
    def test_report_header_and_files(self):
        result = presence_score.score(DATA, PREDICTIONS, LABELS)
        text = presence_score.format_report(result)
        self.assertIn("disagree most", text)
        self.assertIn("not an absolute accuracy", text)
        self.assertIn("small sample", text)
        self.assertIn("not detected", text)
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "presence.md"
            presence_score.write_report(result, out)
            self.assertEqual(out.read_text(), text)
            self.assertEqual(json.loads(out.with_suffix(".json").read_text())["unsure_people"], 1)


class CommandLineTest(unittest.TestCase):
    def test_score_through_the_command_line(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "data.json").write_text(json.dumps(DATA))
            (folder / "predictions.json").write_text(json.dumps(PREDICTIONS))
            with self.assertRaises(SystemExit) as caught:
                run.main(["presence-score", "--dir", str(folder), "--out", str(folder / "r.md")])
            self.assertIn("labels.json", str(caught.exception))
            (folder / "labels.json").write_text(json.dumps({"1": LABELS["1"]}))
            with self.assertRaises(SystemExit) as caught:
                run.main(["presence-score", "--dir", str(folder), "--out", str(folder / "r.md")])
            self.assertIn("snap 2 person 0", str(caught.exception))
            (folder / "labels.json").write_text(json.dumps(LABELS))
            run.main(["presence-score", "--dir", str(folder), "--out", str(folder / "r.md")])
            self.assertTrue((folder / "r.md").is_file())


if __name__ == "__main__":
    unittest.main()
