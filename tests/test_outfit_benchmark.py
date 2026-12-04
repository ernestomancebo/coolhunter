"""strategy-bench: single-person recall and multi-person disagreement of the whole and person-first strategies."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from coolhunter_core.testing import CropSegmenter, FakePersonModel, rect_masks
from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [
    str(ROOT / "embedder_eval"),
    str(ROOT / "outfit_assembly"),
    str(ROOT / "oceans_snaps"),
]
import benchmark
import run

SHAPE = (200, 300)


def person(index, top=0, bottom=100):
    return {"index": index, "box": [0.0, float(top), 10.0, float(bottom)]}


def garment(cls, person_index, status="assigned", score=0.9):
    return {
        "id": "0",
        "class": cls,
        "person": person_index,
        "status": status,
        "score": score,
    }


def result(garments, people=None, seconds=1.0):
    return {
        "people": people if people is not None else [person(0)],
        "garments": garments,
        "seconds": seconds,
        "people_seconds": 0.1,
        "notes": [],
    }


def item(our_class, english="thing", ambiguous=False):
    return {
        "our_class": our_class,
        "english": english,
        "ambiguous": ambiguous,
        "kind": "mapped",
    }


class MainPersonTest(unittest.TestCase):
    def test_the_tallest_box_wins_and_a_tie_goes_to_the_lower_index(self):
        self.assertEqual(
            benchmark.main_person(
                [person(0, 0, 50), person(1, 0, 120), person(2, 0, 120)]
            ),
            1,
        )

    def test_nobody(self):
        self.assertIsNone(benchmark.main_person([]))


class ClassSetsTest(unittest.TestCase):
    def test_sorted_classes_of_the_assigned_garments_per_person_duplicates_and_unknowns_left_out(
        self,
    ):
        garments = [
            garment("top", 0),
            garment("pants", 0),
            garment("top", 0, "duplicate"),
            garment("bag", None, "unknown"),
            garment("footwear", 1),
            garment("footwear", 1),
        ]
        self.assertEqual(
            benchmark.class_sets(result(garments, [person(0), person(1), person(2)])),
            [["pants", "top"], ["footwear"], []],
        )


class SingleRecallTest(unittest.TestCase):
    def setUp(self):
        self.snaps = [
            {
                "id": 1,
                "items": [
                    item("top"),
                    item("pants"),
                    item("outer", "coat", ambiguous=True),
                ],
            },
            {
                "id": 2,
                "items": [item("top"), item("sunglasses", "glasses", ambiguous=True)],
            },
            {"id": 3, "items": [item("headwear")]},
        ]
        self.people = {"1": "single", "2": "single", "3": "single"}

    def count(self, results):
        return benchmark.single_recall(self.snaps, self.people, results)

    def test_labelled_detected_recall_and_unlisted_from_the_main_person_only(self):
        whole = {
            "1": result(
                [garment("top", 0), garment("bag", 0), garment("pants", 1)],
                [person(0, 0, 100), person(1, 0, 40)],
            ),
            "2": result([garment("sunglasses", 0), garment("top", 0, "duplicate")]),
            "3": result([garment("bag", 0), garment("bag", 0, "unknown")]),
        }
        out = self.count(whole)
        self.assertEqual(
            out["top"], {"labelled": 2, "detected": 1, "recall": 0.5, "unlisted": 0}
        )
        # pants of snap 1 belong to the smaller second person: not counted; the ambiguous coat is not labelled
        self.assertEqual(
            out["pants"], {"labelled": 1, "detected": 0, "recall": 0.0, "unlisted": 0}
        )
        self.assertEqual(
            out["outer"], {"labelled": 0, "detected": 0, "recall": None, "unlisted": 0}
        )
        self.assertEqual(
            out["sunglasses"],
            {"labelled": 1, "detected": 1, "recall": 1.0, "unlisted": 0},
        )
        self.assertEqual(
            out["headwear"],
            {"labelled": 1, "detected": 0, "recall": 0.0, "unlisted": 0},
        )
        self.assertEqual(
            out["bag"], {"labelled": 0, "detected": 0, "recall": None, "unlisted": 2}
        )  # snaps 1 and 3

    def test_a_listed_ambiguous_class_is_not_unlisted_and_the_coat_counts_as_listed(
        self,
    ):
        out = self.count(
            {"1": result([garment("outer", 0)]), "2": result([]), "3": result([])}
        )
        self.assertEqual(
            out["outer"]["unlisted"], 0
        )  # the snap lists a coat (ambiguous), so it is listed

    def test_paired_footwear_counts_once_per_person_and_other_classes_each(self):
        out = self.count(
            {
                "1": result(
                    [
                        garment("footwear", 0),
                        garment("footwear", 0),
                        garment("belt", 0),
                        garment("belt", 0),
                    ]
                ),
                "2": result([]),
                "3": result([]),
            }
        )
        self.assertEqual((out["footwear"]["unlisted"], out["belt"]["unlisted"]), (1, 2))

    def test_no_person_detected_finds_nothing(self):
        out = self.count(
            {"1": result([], []), "2": result([], []), "3": result([], [])}
        )
        self.assertEqual(out["top"]["detected"], 0)

    def test_only_street_classes_are_reported(self):
        out = self.count(
            {"1": result([garment("dress", 0)]), "2": result([]), "3": result([])}
        )
        self.assertEqual(set(out), set(benchmark.STREET_CLASSES))

    def test_a_snap_without_a_result_is_an_error(self):
        with self.assertRaises(KeyError):
            self.count({"1": result([])})


class VerdictTest(unittest.TestCase):
    def cell(self, labelled, detected, unlisted):
        return {
            "labelled": labelled,
            "detected": detected,
            "recall": detected / labelled if labelled else None,
            "unlisted": unlisted,
        }

    def test_constants(self):
        self.assertEqual(
            (benchmark.MIN_GAIN, benchmark.MAX_UNLISTED_RISE, benchmark.SMALL_SAMPLE),
            (0.05, 0.10, 20),
        )

    def test_better_at_exactly_five_points_and_ten_percent(self):
        v = benchmark.verdict(self.cell(20, 10, 10), self.cell(20, 11, 11))
        self.assertEqual(v["verdict"], "B better")
        self.assertAlmostEqual(v["recall_gain"], 0.05)
        self.assertFalse(v["small_sample"])

    def test_not_better_just_under_five_points(self):
        self.assertEqual(
            benchmark.verdict(self.cell(40, 20, 0), self.cell(40, 21, 0))["verdict"],
            "no clear difference",
        )
        self.assertEqual(
            benchmark.verdict(self.cell(40, 20, 0), self.cell(40, 22, 0))["verdict"],
            "B better",
        )

    def test_not_better_when_unlisted_rises_by_more_than_ten_percent(self):
        self.assertEqual(
            benchmark.verdict(self.cell(20, 10, 10), self.cell(20, 14, 12))["verdict"],
            "no clear difference",
        )

    def test_unlisted_may_rise_from_zero_only_to_zero(self):
        self.assertEqual(
            benchmark.verdict(self.cell(20, 10, 0), self.cell(20, 14, 1))["verdict"],
            "no clear difference",
        )
        self.assertEqual(
            benchmark.verdict(self.cell(20, 10, 0), self.cell(20, 14, 0))["verdict"],
            "B better",
        )

    def test_worse_is_no_clear_difference_too(self):
        self.assertEqual(
            benchmark.verdict(self.cell(30, 20, 5), self.cell(30, 10, 0))["verdict"],
            "no clear difference",
        )

    def test_small_sample_under_twenty_labelled_items(self):
        self.assertTrue(
            benchmark.verdict(self.cell(19, 5, 0), self.cell(19, 9, 0))["small_sample"]
        )

    def test_no_labelled_items(self):
        v = benchmark.verdict(self.cell(0, 0, 3), self.cell(0, 0, 0))
        self.assertEqual(
            (v["verdict"], v["recall_gain"], v["small_sample"]),
            ("no clear difference", None, True),
        )


class MedianTest(unittest.TestCase):
    def test_median_seconds(self):
        self.assertEqual(
            benchmark.median_seconds(
                {
                    "1": result([], seconds=3.0),
                    "2": result([], seconds=1.0),
                    "3": result([], seconds=2.0),
                }
            ),
            2.0,
        )
        self.assertIsNone(benchmark.median_seconds({}))


class DisagreementTest(unittest.TestCase):
    def test_per_person_sets_scores_and_garment_counts(self):
        people = [person(0), person(1)]
        a = {
            "1": result(
                [garment("top", 0), garment("pants", 0), garment("bag", 1)], people
            ),
            "2": result([garment("top", 0)], people),
            "3": result([garment("top", 0)], [person(0)]),
        }
        b = {
            "1": result(
                [
                    garment("top", 0),
                    garment("footwear", 0),
                    garment("bag", 1),
                    garment("top", 1),
                ],
                people,
            ),
            "2": result([garment("top", 0)], people),
            "3": result([garment("top", 0)], [person(0)]),
        }
        out = benchmark.disagreement(a, b)
        self.assertEqual(
            out["snaps"]["1"]["score"], 3
        )  # person 0: pants vs footwear (2); person 1: top (1)
        self.assertEqual(
            out["snaps"]["1"]["people"][0],
            {
                "person": 0,
                "whole": ["pants", "top"],
                "person_first": ["footwear", "top"],
                "difference": 2,
            },
        )
        self.assertEqual(out["snaps"]["2"]["score"], 0)
        self.assertEqual((out["whole_only"], out["person_first_only"]), (1, 2))
        self.assertEqual(out["snaps"]["1"]["people"][1]["person_first"], ["bag", "top"])

    def test_top_snaps_by_score_then_id_and_capped(self):
        a = {str(n): result([garment("top", 0)]) for n in range(20)}
        b = {
            str(n): result(
                [garment("top", 0)]
                + [garment(c, 0) for c in ("footwear", "pants", "outer")[: n % 4]]
            )
            for n in range(20)
        }
        out = benchmark.disagreement(a, b)
        top = benchmark.top_snaps(out, 15)
        self.assertEqual(len(top), 15)
        self.assertEqual(
            [t["score"] for t in top], sorted((t["score"] for t in top), reverse=True)
        )
        self.assertEqual(
            top[0]["snap"], "11"
        )  # score 3 for 3, 7, 11, 15 and 19: ids are ordered as text
        self.assertEqual(benchmark.top_snaps(out, 0), [])

    def test_people_must_agree_between_the_strategies(self):
        with self.assertRaises(ValueError):
            benchmark.disagreement(
                {"1": result([], [person(0)])},
                {"1": result([], [person(0), person(1)])},
            )


class PerPhotoPersons:
    """Person model giving each snap folder its own people (the folder name is the snap id)."""

    def __init__(self, by_snap):
        self.models = {
            snap: FakePersonModel(
                boxes,
                SHAPE,
                rect_masks(
                    SHAPE,
                    [
                        (int(y1), int(y2), int(x1), int(x2))
                        for x1, y1, x2, y2, _ in boxes
                    ],
                ),
            )
            for snap, boxes in by_snap.items()
        }

    def predict(self, source, **kwargs):
        return self.models[Path(source).parent.name].predict(source, **kwargs)


class WholeAndCropSegmenter(CropSegmenter):
    """Finds the same top for any photo: on the whole photo at rows 40-100, cols 25-95; in a person's crop at the place
    that is the same top for a person whose box starts at x 20 / y 10 (crop origin x 10, y 0) or x 180 / y 20 (170, 3)."""

    def predict(self, source, **kwargs):
        if isinstance(source, str):
            detections = [(0, 0.9, (40, 100, 25, 95))]
        else:
            detections = [(0, 0.9, (40, 100, 15, 85))]
        self.responses = {len(self.calls): detections}
        return super().predict(source, **kwargs)


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.images = self.root / "images"
        for snap in ("1", "2", "3"):
            (self.images / snap).mkdir(parents=True)
            Image.new("RGB", (SHAPE[1], SHAPE[0]), (128, 128, 128)).save(
                self.images / snap / "main.jpg"
            )
        (self.root / "mine" / "ern-1").mkdir(parents=True)
        self.extra = self.root / "mine" / "ern-1" / "photo.jpg"
        Image.new("RGB", (SHAPE[1], SHAPE[0]), (128, 128, 128)).save(self.extra)
        self.snaps = self.root / "snaps-mapped.jsonl"
        self.snaps.write_text(
            "".join(
                json.dumps(s) + "\n"
                for s in [
                    {"id": 1, "items": [item("top"), item("bag")]},
                    {"id": 2, "items": [item("top"), item("pants")]},
                ]
            )
        )
        self.people_file = self.root / "people.jsonl"
        self.people_file.write_text(
            "".join(
                json.dumps(t) + "\n"
                for t in [
                    {"id": 1, "subset": "single"},
                    {"id": 2, "subset": "single"},
                    {"id": 3, "subset": "multi"},
                ]
            )
        )
        one, two = (
            (20, 10, 120, 190, 0.9),
            [(20, 10, 120, 190, 0.9), (180, 20, 280, 190, 0.8)],
        )
        self.persons = PerPhotoPersons({"1": [one], "2": [one], "3": two, "ern-1": two})
        self.segmenter = WholeAndCropSegmenter([], SHAPE)
        self.cache = self.root / "cache"
        self.out = self.root / "results" / "strategy-bench.md"
        self.loads = 0

    def get_models(self):
        self.loads += 1
        return self.segmenter, self.persons

    def bench(self, extra=(), get_models=None):
        return benchmark.run_benchmark(
            photos_dir=self.images,
            snaps_path=self.snaps,
            people_path=self.people_file,
            extra_photos=list(extra),
            cache_dir=self.cache,
            out=self.out,
            get_models=get_models or self.get_models,
        )

    def test_reports_recall_disagreement_and_files(self):
        report = self.bench([self.extra])
        single = report["single"]
        self.assertEqual(single["snaps"], 2)
        for strategy in benchmark.STRATEGIES:
            classes = single["strategies"][strategy]["classes"]
            self.assertEqual(
                classes["top"],
                {"labelled": 2, "detected": 2, "recall": 1.0, "unlisted": 0},
            )
            self.assertEqual(classes["bag"]["detected"], 0)
            self.assertEqual(
                classes["pants"],
                {"labelled": 1, "detected": 0, "recall": 0.0, "unlisted": 0},
            )
        self.assertEqual(single["verdicts"]["top"]["verdict"], "no clear difference")
        multi = report["multi"]
        self.assertEqual((multi["snaps"], multi["extra_photos"]), (2, 1))
        # whole finds one top for the left person only; person first finds a top for each person
        self.assertEqual((multi["whole_only"], multi["person_first_only"]), (0, 2))
        self.assertEqual([t["score"] for t in multi["top"]], [1, 1])
        full = json.loads((self.cache / "disagreement.json").read_text())
        self.assertEqual(
            full["snaps"]["3"]["people"][1],
            {"person": 1, "whole": [], "person_first": ["top"], "difference": 1},
        )
        self.assertEqual(set(full["snaps"]), {"3", "ern-1"})
        md = self.out.read_text()
        self.assertIn("| top |", md)
        self.assertEqual(
            json.loads(self.out.with_suffix(".json").read_text()),
            json.loads(json.dumps(report)),
        )

    def test_a_second_run_reads_the_cache_and_loads_no_model(self):
        first = self.bench([self.extra])
        loads = self.loads
        second = self.bench(
            [self.extra],
            get_models=mock.Mock(side_effect=AssertionError("models loaded")),
        )
        self.assertEqual(self.loads, loads)
        self.assertEqual(json.loads(json.dumps(second)), json.loads(json.dumps(first)))
        self.assertEqual(
            len(list(self.cache.glob("*.json"))), 2 * 4 + 1
        )  # 4 photos x 2 strategies, plus disagreement.json

    def test_each_photo_detects_its_people_once_for_both_strategies(self):
        self.bench()
        self.assertEqual(len(self.persons.models["1"].calls), 1)
        self.assertEqual(len(self.persons.models["3"].calls), 1)

    def test_changed_parameters_recompute(self):
        self.bench()
        before = self.loads
        benchmark.run_benchmark(
            photos_dir=self.images,
            snaps_path=self.snaps,
            people_path=self.people_file,
            extra_photos=[],
            cache_dir=self.cache,
            out=self.out,
            get_models=self.get_models,
            seg_conf=0.5,
        )
        self.assertGreater(self.loads, before)

    def test_a_missing_photo_is_an_error_naming_it(self):
        (self.images / "2" / "main.jpg").unlink()
        with self.assertRaises(SystemExit) as caught:
            self.bench()
        self.assertIn("2", str(caught.exception))


class CommandTest(unittest.TestCase):
    def test_defaults(self):
        args = run.parse_args(run.build_parser(), ["strategy-bench"])
        self.assertEqual(args.cache_dir, Path("ml/datasets/embedder-eval-strategy"))
        self.assertEqual(
            args.out, ROOT / "outfit_assembly" / "results" / "strategy-bench.md"
        )
        self.assertEqual(args.person_weights, "yolo11n-seg.pt")
        self.assertEqual((args.person_conf, args.seg_conf), (0.3, 0.25))
        self.assertEqual(args.photos_dir, Path("ml/datasets/oceans-snaps/images"))
        self.assertIsNone(args.extra_photos)

    def test_the_command_runs_the_benchmark_with_its_arguments(self):
        with (
            mock.patch(
                "benchmark.run_benchmark", return_value={"single": {}, "multi": {}}
            ) as bench,
            mock.patch("benchmark.format_report", return_value="REPORT"),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            run.main(
                [
                    "strategy-bench",
                    "--extra-photos",
                    "a/ern-1/p.jpg",
                    "--no-proximity",
                    "--seg-conf",
                    "0.4",
                ]
            )
        kwargs = bench.call_args.kwargs
        self.assertEqual(kwargs["extra_photos"], [Path("a/ern-1/p.jpg")])
        self.assertFalse(kwargs["proximity"])
        self.assertEqual(kwargs["seg_conf"], 0.4)
        self.assertIn("REPORT", out.getvalue())

    def test_a_missing_segmenter_is_an_error_only_when_models_are_needed(self):
        with TemporaryDirectory() as tmp:
            loader = benchmark.model_loader(Path(tmp) / "missing.pt", "yolo11n-seg.pt")
            with self.assertRaises(SystemExit):
                loader()

    def test_justfile_has_the_recipe(self):
        text = (Path(__file__).parents[1] / "Justfile").read_text()
        self.assertIn("strategy-bench *args:", text)
        self.assertIn("run.py strategy-bench", text)


if __name__ == "__main__":
    unittest.main()
