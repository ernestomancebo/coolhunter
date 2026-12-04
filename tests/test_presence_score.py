"""presence-score on a small hand-computed example: counts, unsure people, undetected garments, the paired comparison."""

import json
import random
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [
    str(ROOT / "embedder_eval"),
    str(ROOT / "outfit_assembly"),
    str(ROOT / "oceans_snaps"),
]
import presence_score
import run


def person(index):
    return {"index": index, "box": [0, 0, 1, 1], "mask": f"masks/x-person{index}.png"}


DATA = {
    "classes": [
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
    ],
    "snaps": [
        {
            "snap": "1",
            "photo": "photos/1.jpg",
            "width": 1,
            "height": 1,
            "people": [person(0), person(1)],
        },
        {
            "snap": "2",
            "photo": "photos/2.jpg",
            "width": 1,
            "height": 1,
            "people": [person(0), person(1)],
        },
    ],
}
PREDICTIONS = {
    "1": {
        "whole": {"0": ["footwear", "top"], "1": ["bag"]},
        "person_first": {"0": ["pants", "top"], "1": []},
    },
    "2": {
        "whole": {"0": ["dress"], "1": ["top"]},
        "person_first": {"0": ["bag", "dress", "footwear"], "1": []},
    },
}


def entry(classes, confirmed=False, unsure=False):
    return {"classes": classes, "confirmed": confirmed, "unsure": unsure}


LABELS = {
    "1": {
        "people": {"0": entry(["top", "pants"]), "1": entry(["bag"])},
        "undetected": {"classes": [], "confirmed": True},
    },
    "2": {
        "people": {"0": entry(["dress", "footwear"]), "1": entry(["top"], unsure=True)},
        "undetected": {"classes": ["sunglasses"], "confirmed": True},
    },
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
        self.assertEqual(
            (footwear["precision"], footwear["recall"], footwear["f1"]), (0.0, 0.0, 0.0)
        )
        bag = self.cell("person_first", "bag")
        self.assertEqual((bag["tp"], bag["fp"], bag["fn"]), (0, 1, 1))
        pants = self.cell("person_first", "pants")
        self.assertEqual(
            (pants["tp"], pants["fn"], pants["recall"], pants["precision"]),
            (1, 0, 1.0, 1.0),
        )
        top = self.cell(
            "whole", "top"
        )  # the unsure person's top does not count anywhere
        self.assertEqual((top["tp"], top["fp"], top["fn"]), (1, 0, 0))

    def test_undefined_rates_are_none(self):
        belt = self.cell("whole", "belt")
        self.assertEqual(
            (belt["tp"], belt["fp"], belt["fn"], belt["support"]), (0, 0, 0, 0)
        )
        self.assertEqual(
            (belt["precision"], belt["recall"], belt["f1"]), (None, None, None)
        )

    def test_undetected_classes_are_false_negatives_for_both_and_reported_apart(self):
        for strategy in ("whole", "person_first"):
            sunglasses = self.cell(strategy, "sunglasses")
            self.assertEqual(
                (sunglasses["tp"], sunglasses["fp"], sunglasses["fn"]), (0, 0, 1)
            )
            self.assertEqual(sunglasses["fn_undetected"], 1)
        self.assertEqual(
            self.result["missed_undetected"],
            {"total": 1, "by_class": {"sunglasses": 1}},
        )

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
        self.assertEqual(
            (by_snap["1"]["winner"], by_snap["2"]["winner"]),
            ("person_first", "person_first"),
        )
        self.assertEqual(
            (paired["person_first_wins"], paired["whole_wins"], paired["ties"]),
            (2, 0, 0),
        )
        self.assertAlmostEqual(
            paired["mean_difference"], ((0.8 - 4 / 6) + (4 / 6 - 0.5)) / 2
        )

    def test_ties_and_a_snap_with_nothing_to_score(self):
        data = {
            "classes": DATA["classes"],
            "snaps": [
                {**DATA["snaps"][0], "people": [person(0)]},
                {**DATA["snaps"][0], "snap": "3", "people": [person(0)]},
                {**DATA["snaps"][0], "snap": "4", "people": [person(0)]},
            ],
        }
        predictions = {
            "1": {"whole": {"0": ["top"]}, "person_first": {"0": ["top"]}},
            "3": {"whole": {"0": ["top"]}, "person_first": {"0": []}},
            "4": {"whole": {"0": []}, "person_first": {"0": []}},
        }
        labels = {
            s: {
                "people": {"0": entry(["top"] if s != "4" else [], confirmed=True)},
                "undetected": {"classes": [], "confirmed": True},
            }
            for s in ("1", "3", "4")
        }
        paired = presence_score.score(data, predictions, labels)["paired"]
        by_snap = {s["snap"]: s for s in paired["snaps"]}
        self.assertEqual(by_snap["1"]["winner"], "tie")
        self.assertEqual(
            by_snap["3"]["winner"], "whole"
        )  # whole finds the top, person-first misses it
        self.assertEqual(
            by_snap["4"]["winner"], "tie"
        )  # nothing worn, nothing assigned: both perfect
        self.assertEqual(
            (paired["person_first_wins"], paired["whole_wins"], paired["ties"]),
            (0, 1, 2),
        )
        self.assertAlmostEqual(paired["mean_difference"], -1 / 3)

    def test_a_person_missing_from_the_predictions_predicts_nothing(self):
        predictions = {
            **PREDICTIONS,
            "1": {
                "whole": {"0": ["top", "pants"]},
                "person_first": {"0": ["top", "pants"]},
            },
        }
        micro = presence_score.score(DATA, predictions, LABELS)["strategies"]["whole"][
            "micro"
        ]
        self.assertEqual(
            (micro["tp"], micro["fp"], micro["fn"]), (3, 0, 3)
        )  # pants found, bag of person 1 missed


GOLDEN_SINGLE = '# Presence labels: whole (A) against person_first (B)\n\nThe 2 images were chosen where the strategies disagree most, so these numbers compare the strategies on contested cases; they are not an absolute accuracy.\n\n3 detected people scored; 1 flagged "can\'t tell" and left out of every count. A (person, class) pair is a true positive when the person wears the class and the strategy assigned it to them; garments a strategy left unassigned count for neither side.\n\nClasses worn by people the detector missed (1, sunglasses 1) were missed because the person was not detected: they are false negatives for both strategies and are included in the fn column.\n\n## Per class\n\n| class | labelled pairs | A tp | A fp | A fn | A prec | A rec | A F1 | B tp | B fp | B fn | B prec | B rec | B F1 | fn, not detected |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n| headwear (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| sunglasses (small sample) | 1 | 0 | 0 | 1 | - | 0.000 | 0.000 | 0 | 0 | 1 | - | 0.000 | 0.000 | 1 |\n| scarf/tie (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| top (small sample) | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0 |\n| outer (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| dress (small sample) | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0 |\n| bag (small sample) | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0 | 1 | 1 | 0.000 | 0.000 | 0.000 | 0 |\n| belt (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| pants (small sample) | 1 | 0 | 0 | 1 | - | 0.000 | 0.000 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0 |\n| skirt (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| shorts (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |\n| footwear (small sample) | 1 | 0 | 1 | 1 | 0.000 | 0.000 | 0.000 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 0 |\n\nSmall sample: fewer than 10 labelled pairs.\n\n## Overall (micro)\n\n| strategy | tp | fp | fn | precision | recall | F1 |\n| --- | --- | --- | --- | --- | --- | --- |\n| A whole | 3 | 1 | 3 | 0.750 | 0.500 | 0.600 |\n| B person_first | 4 | 1 | 2 | 0.800 | 0.667 | 0.727 |\n\n## Paired comparison over snaps\n\n| snap | A F1 | B F1 | B minus A | winner |\n| --- | --- | --- | --- | --- |\n| 1 | 0.667 | 0.800 | +0.133 | B |\n| 2 | 0.500 | 0.667 | +0.167 | B |\n\nB wins 2, A wins 0, ties 0; mean F1 difference (B minus A) 0.150.\n'


def shifted(suffix):
    """The example moved to snap ids 1<suffix>, 2<suffix> so two copies are disjoint."""
    rename = {"1": "1" + suffix, "2": "2" + suffix}
    data = {
        "classes": DATA["classes"],
        "snaps": [{**s, "snap": rename[s["snap"]]} for s in DATA["snaps"]],
    }
    return (
        data,
        {rename[k]: v for k, v in PREDICTIONS.items()},
        {rename[k]: v for k, v in LABELS.items()},
    )


class MergeTest(unittest.TestCase):
    def test_single_dir_report_is_unchanged(self):
        self.assertEqual(
            presence_score.format_report(
                presence_score.score(DATA, PREDICTIONS, LABELS)
            ),
            GOLDEN_SINGLE,
        )

    def test_union_scores_like_one_dir_with_both_batches(self):
        first, second = shifted("a"), shifted("b")
        union = presence_score.score_batches([("one", *first), ("two", *second)])
        merged = presence_score.merge(*zip(first, second, strict=True))
        direct = presence_score.score(*merged)
        for key in ("snaps", "people_scored", "unsure_people", "strategies", "paired"):
            self.assertEqual(union[key], direct[key])
        self.assertEqual(union["snaps"], 4)
        self.assertEqual(union["strategies"]["whole"]["micro"]["tp"], 6)

    def test_a_snap_in_two_dirs_is_refused_with_its_id(self):
        with self.assertRaises(ValueError) as caught:
            presence_score.score_batches(
                [("one", DATA, PREDICTIONS, LABELS), ("two", DATA, PREDICTIONS, LABELS)]
            )
        self.assertIn("snap 1", str(caught.exception))
        self.assertIn("one", str(caught.exception))

    def test_per_batch_micro_and_the_header_statement(self):
        result = presence_score.score_batches(
            [("one", *shifted("a")), ("two", *shifted("b"))]
        )
        self.assertEqual([b["label"] for b in result["batches"]], ["one", "two"])
        self.assertEqual(
            result["batches"][0]["whole"]["f1"],
            presence_score.score(DATA, PREDICTIONS, LABELS)["strategies"]["whole"][
                "micro"
            ]["f1"],
        )
        text = presence_score.format_report(result)
        self.assertIn(
            "the batches together cover every multi-person photo we have, so the union is not selected by "
            "disagreement",
            text,
        )
        self.assertNotIn("disagree most", text)
        self.assertIn("## Per batch", text)
        self.assertIn("| one | 2 |", text)
        self.assertNotIn("## Per batch", GOLDEN_SINGLE)

    def test_one_batch_through_score_batches_equals_plain_score(self):
        result = presence_score.score_batches([("one", DATA, PREDICTIONS, LABELS)])
        self.assertNotIn("batches", result)
        self.assertEqual(presence_score.format_report(result), GOLDEN_SINGLE)

    def test_unfinished_snaps_of_any_batch_are_named(self):
        with self.assertRaises(presence_score.UnfinishedError) as caught:
            presence_score.score_batches(
                [("one", *shifted("a")), ("two", *shifted("b")[:2], {})]
            )
        self.assertIn("snap 1b person 0", str(caught.exception))


def with_subset(batch, subset):
    """A shifted batch whose predictions record `subset` for every snap."""
    data, predictions, labels = batch
    return data, {k: {**v, "subset": subset} for k, v in predictions.items()}, labels


class StratifiedTest(unittest.TestCase):
    def setUp(self):
        self.multi = with_subset(shifted("m"), "multi")
        self.single = with_subset(shifted("s"), "single")
        self.result = presence_score.score_batches(
            [("one", *self.multi), ("two", *self.single)]
        )

    def test_each_stratum_scores_like_its_own_snaps(self):
        for name, batch in (("multi", self.multi), ("single", self.single)):
            alone = presence_score.score(*batch)
            stratum = self.result["strata"][name]
            self.assertEqual(stratum["snaps"], 2)
            for st in presence_score.STRATEGIES:
                self.assertEqual(stratum[st], alone["strategies"][st]["micro"])
            self.assertEqual(stratum["paired"], alone["paired"])
        self.assertEqual(self.result["strata"]["source"], {"recorded": 4})

    def test_bootstrap_per_stratum_only_from_fifteen_snaps(self):
        self.assertNotIn("bootstrap", self.result["strata"]["multi"]["paired"])
        many = presence_score.score_batches(
            [(k, *with_subset(shifted(k), "single")) for k in "abcdefgh"]
            + [("m", *self.multi)]
        )
        self.assertIn("bootstrap", many["strata"]["single"]["paired"])
        self.assertNotIn("bootstrap", many["strata"]["multi"]["paired"])

    def test_report_section_header_tables_and_union(self):
        text = presence_score.format_report(self.result)
        self.assertIn("## Stratified", text)
        self.assertIn("reported separately", text)
        self.assertIn("no weighting", text)
        self.assertIn("recorded by presence-build", text)
        self.assertNotIn("together cover every multi-person photo", text)
        for needle in (
            "Multi-person snaps (2)",
            "Single-person snaps (2)",
            "Union (4 snaps)",
            "mean F1 difference",
            "Bootstrap not reported",
        ):
            self.assertIn(needle, text)
        self.assertEqual(
            text.count("| A whole | 3 | 1 | 3 |"), 2
        )  # one row per stratum
        self.assertEqual(
            text.count("| A whole | 6 | 2 | 6 |"), 2
        )  # overall micro and the union table

    def test_subset_inferred_from_people_jsonl_then_the_id_pattern(self):
        plain = [("one", *shifted("m")), ("two", *shifted("s"))]
        result = presence_score.score_batches(
            plain, people={"1s": "single", "2s": "single", "1m": "multi", "2m": "multi"}
        )
        self.assertEqual(result["strata"]["source"], {"people.jsonl": 4})
        self.assertEqual(result["strata"]["single"]["snaps"], 2)
        self.assertIn(
            "inferred from people.jsonl", presence_score.format_report(result)
        )
        # no people.jsonl: every snap of the older folders is multi (numeric OCEANS ids and ern-* extras)
        old = presence_score.score_batches(plain)
        self.assertNotIn("strata", old)
        old = presence_score.score_batches(
            plain, people={"1s": "single", "2s": "single"}
        )  # 1m, 2m by the pattern
        self.assertEqual(
            old["strata"]["source"], {"people.jsonl": 2, "snap id pattern": 2}
        )
        self.assertIn("snap id pattern", presence_score.format_report(old))

    def test_old_folders_alone_keep_their_output(self):
        plain = [("one", *shifted("a")), ("two", *shifted("b"))]
        text = presence_score.format_report(presence_score.score_batches(plain))
        self.assertNotIn("Stratified", text)
        self.assertEqual(
            presence_score.format_report(
                presence_score.score_batches(plain[:1], people={"1a": "multi"})
            ),
            presence_score.format_report(presence_score.score(*shifted("a"))),
        )

    def test_a_bad_subset_value_is_refused(self):
        with self.assertRaises(ValueError):
            presence_score.score_batches([("x", *with_subset(shifted("a"), "both"))])

    def test_command_line_reads_people_jsonl(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, batch in (("a", shifted("m")), ("b", shifted("s"))):
                (root / name).mkdir()
                data, predictions, labels = batch
                (root / name / "data.json").write_text(json.dumps(data))
                (root / name / "predictions.json").write_text(json.dumps(predictions))
                (root / name / "labels.json").write_text(json.dumps(labels))
            people = root / "people.jsonl"
            people.write_text(
                "\n".join(json.dumps({"id": i, "subset": "single"}) for i in (1, 2))
                + "\n"
            )
            out = root / "r.md"
            args = [
                "presence-score",
                "--dir",
                str(root / "a"),
                "--dir",
                str(root / "b"),
                "--out",
                str(out),
            ]
            run.main(
                [*args, "--people", str(root / "none.jsonl")]
            )  # absent file: pattern inference, all multi
            self.assertNotIn("Stratified", out.read_text())
            people.write_text(
                "\n".join(
                    json.dumps({"id": i, "subset": "single"}) for i in ("1s", "2s")
                )
                + "\n"
            )
            run.main([*args, "--people", str(people)])
            self.assertIn("Single-person snaps (2)", out.read_text())


class BootstrapTest(unittest.TestCase):
    def test_constant_difference_gives_a_degenerate_interval(self):
        low, high = presence_score.bootstrap_interval([0.1] * 20)
        self.assertAlmostEqual(low, 0.1)
        self.assertAlmostEqual(high, 0.1)

    def test_interval_contains_the_mean_and_is_wider_with_more_spread(self):
        narrow = [0.1, 0.12, 0.08, 0.1] * 5
        wide = [0.5, -0.3, 0.4, -0.2] * 5
        for values in (narrow, wide):
            low, high = presence_score.bootstrap_interval(values)
            self.assertLessEqual(low, sum(values) / len(values))
            self.assertGreaterEqual(high, sum(values) / len(values))
        n_low, n_high = presence_score.bootstrap_interval(narrow)
        w_low, w_high = presence_score.bootstrap_interval(wide)
        self.assertLess(n_high - n_low, w_high - w_low)

    def test_is_seeded_and_does_not_touch_the_global_random_state(self):
        values = [0.3, -0.1, 0.2, 0.0, 0.5] * 4
        random.seed(5)
        before = random.random()
        random.seed(5)
        first = presence_score.bootstrap_interval(values)
        self.assertEqual(random.random(), before)
        self.assertEqual(first, presence_score.bootstrap_interval(values))
        self.assertEqual(presence_score.BOOTSTRAP_RESAMPLES, 10000)

    def test_only_reported_from_fifteen_snaps(self):
        self.assertNotIn(
            "bootstrap", presence_score.score(DATA, PREDICTIONS, LABELS)["paired"]
        )
        many = presence_score.score_batches(
            [(k, *shifted(k)) for k in "abcdefgh"]
        )  # 16 snaps
        boot = many["paired"]["bootstrap"]
        self.assertEqual(boot["resamples"], 10000)
        self.assertLessEqual(boot["low"], many["paired"]["mean_difference"])
        self.assertGreaterEqual(boot["high"], many["paired"]["mean_difference"])
        self.assertIn("95% interval", presence_score.format_report(many))


class UnfinishedTest(unittest.TestCase):
    def test_names_every_unfinished_snap_person_and_undetected(self):
        labels = {
            "1": {
                "people": {"0": entry(["top"])},
                "undetected": {"classes": [], "confirmed": False},
            }
        }
        with self.assertRaises(presence_score.UnfinishedError) as caught:
            presence_score.score(DATA, PREDICTIONS, labels)
        message = str(caught.exception)
        for needle in (
            "snap 1 person 1",
            "snap 1 not detected",
            "snap 2 person 0",
            "snap 2 person 1",
            "snap 2 not detected",
        ):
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
            self.assertEqual(
                json.loads(out.with_suffix(".json").read_text())["unsure_people"], 1
            )


class CommandLineTest(unittest.TestCase):
    def test_score_through_the_command_line(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "data.json").write_text(json.dumps(DATA))
            (folder / "predictions.json").write_text(json.dumps(PREDICTIONS))
            with self.assertRaises(SystemExit) as caught:
                run.main(
                    [
                        "presence-score",
                        "--dir",
                        str(folder),
                        "--out",
                        str(folder / "r.md"),
                    ]
                )
            self.assertIn("labels.json", str(caught.exception))
            (folder / "labels.json").write_text(json.dumps({"1": LABELS["1"]}))
            with self.assertRaises(SystemExit) as caught:
                run.main(
                    [
                        "presence-score",
                        "--dir",
                        str(folder),
                        "--out",
                        str(folder / "r.md"),
                    ]
                )
            self.assertIn("snap 2 person 0", str(caught.exception))
            (folder / "labels.json").write_text(json.dumps(LABELS))
            run.main(
                ["presence-score", "--dir", str(folder), "--out", str(folder / "r.md")]
            )
            self.assertTrue((folder / "r.md").is_file())

    def test_several_dirs_are_merged_and_a_repeated_snap_refused(self):
        with TemporaryDirectory() as tmp:
            folders = []
            for suffix in ("a", "b"):
                folder = Path(tmp) / suffix
                folder.mkdir()
                data, predictions, labels = shifted(suffix)
                for name, body in (
                    ("data", data),
                    ("predictions", predictions),
                    ("labels", labels),
                ):
                    (folder / f"{name}.json").write_text(json.dumps(body))
                folders.append(str(folder))
            out = Path(tmp) / "r.md"
            run.main(
                [
                    "presence-score",
                    "--dir",
                    folders[0],
                    "--dir",
                    folders[1],
                    "--out",
                    str(out),
                ]
            )
            self.assertIn("## Per batch", out.read_text())
            with self.assertRaises(SystemExit) as caught:
                run.main(
                    [
                        "presence-score",
                        "--dir",
                        folders[0],
                        "--dir",
                        folders[0],
                        "--out",
                        str(out),
                    ]
                )
            self.assertIn("snap 1a", str(caught.exception))

    def test_default_dir_is_unchanged(self):
        args = run.parse_args(run.build_parser(), ["presence-score"])
        self.assertIsNone(args.dir)  # run_presence_score then uses DEFAULT_PRESENCE_DIR
        self.assertEqual(run.DEFAULT_PRESENCE_DIR, "ml/datasets/embedder-eval-presence")
        args = run.parse_args(
            run.build_parser(), ["presence-score", "--dir", "a", "--dir", "b"]
        )
        self.assertEqual(args.dir, [Path("a"), Path("b")])


if __name__ == "__main__":
    unittest.main()
