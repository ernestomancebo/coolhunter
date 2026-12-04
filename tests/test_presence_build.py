"""presence-build: the fixed selection rule, the blind labelling data, predictions kept apart, refusal to overwrite."""

import json
import random
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coolhunter_core.testing import FakePersonModel, rect_masks
from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [
    str(ROOT / "embedder_eval"),
    str(ROOT / "outfit_assembly"),
    str(ROOT / "oceans_snaps"),
]
import presence_build
import run

SHAPE = (200, 200)
PEOPLE = [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)]


def cache(scores, sets=None):
    """A disagreement.json body: {snap: score}; every snap has two people, whole [top] and person_first [top, bag]."""
    sets = sets or {}
    return {
        "snaps": {
            snap: {
                "score": score,
                "unassigned": {"whole": 0, "person_first": 0},
                "people": sets.get(snap)
                or [
                    {
                        "person": 0,
                        "whole": ["top"],
                        "person_first": ["bag", "top"],
                        "difference": 1,
                    },
                    {
                        "person": 1,
                        "whole": ["pants"],
                        "person_first": ["pants"],
                        "difference": 0,
                    },
                ],
            }
            for snap, score in scores.items()
        },
        "whole_only": 0,
        "person_first_only": 0,
        "total": sum(scores.values()),
    }


class SelectionTest(unittest.TestCase):
    def test_top_n_by_score_descending(self):
        scores = {str(i): i for i in range(1, 30)}
        chosen = presence_build.select_snaps(cache(scores))
        self.assertEqual(chosen, [str(i) for i in range(29, 18, -1)])
        self.assertEqual(presence_build.N_SNAPS, 11)

    def test_ties_break_by_id_as_text_ascending(self):
        scores = {"9": 5, "10": 5, "100": 5, "ern-01": 5, "2": 7, "low": 1}
        self.assertEqual(
            presence_build.select_snaps(cache(scores), 5),
            ["2", "10", "100", "9", "ern-01"],
        )

    def test_fewer_snaps_than_n_takes_all(self):
        self.assertEqual(
            presence_build.select_snaps(cache({"1": 3, "2": 4})), ["2", "1"]
        )


SCORES = {"9": 50, "10": 1, "2": 7, "ern-01": 99, "100": 3}


class RemainingSelectionTest(unittest.TestCase):
    def test_remaining_takes_every_snap_by_id_as_text_not_by_score(self):
        chosen = presence_build.select_snaps(cache(SCORES), select="remaining")
        self.assertEqual(chosen, ["10", "100", "2", "9", "ern-01"])

    def test_exclude_skips_snaps_already_built_in_either_mode(self):
        scores = cache(SCORES)
        self.assertEqual(
            presence_build.select_snaps(
                scores, select="remaining", exclude={"2", "ern-01"}
            ),
            ["10", "100", "9"],
        )
        self.assertEqual(
            presence_build.select_snaps(scores, 2, exclude={"ern-01"}), ["9", "2"]
        )

    def test_n_caps_the_remaining_count_after_the_id_order(self):
        self.assertEqual(
            presence_build.select_snaps(cache(SCORES), 2, select="remaining"),
            ["10", "100"],
        )

    def test_the_default_stays_top_n_and_a_bad_mode_is_refused(self):
        self.assertEqual(presence_build.select_snaps(cache(SCORES), 2), ["ern-01", "9"])
        with self.assertRaises(ValueError):
            presence_build.select_snaps(cache(SCORES), select="nope")

    def test_excluded_snaps_read_data_json_of_each_folder(self):
        with TemporaryDirectory() as tmp:
            one, two = Path(tmp) / "a", Path(tmp) / "b"
            for folder, ids in ((one, ["1", "2"]), (two, ["ern-01"])):
                folder.mkdir()
                (folder / "data.json").write_text(
                    json.dumps({"classes": [], "snaps": [{"snap": i} for i in ids]})
                )
            self.assertEqual(
                presence_build.excluded_snaps([one, two]), {"1", "2", "ern-01"}
            )
            with self.assertRaises(SystemExit) as caught:
                presence_build.excluded_snaps([Path(tmp) / "missing"])
            self.assertIn("data.json", str(caught.exception))


def record(strategy, people, garments):
    """A benchmark per-photo cache record: people is a count, garments [(class, person, status)]."""
    return {
        "snap": "x",
        "strategy": strategy,
        "people": [{"index": i, "box": [0, 0, 1, 1]} for i in range(people)],
        "garments": [
            {"id": str(i), "class": c, "person": p, "status": st, "score": 0.5}
            for i, (c, p, st) in enumerate(garments)
        ],
    }


class RandomSinglesTest(unittest.TestCase):
    SUBSETS = {str(i): "single" for i in range(1, 41)} | {
        "101": "multi",
        "102": "multi",
    }

    def test_draw_is_random_sample_over_ids_sorted_as_text_without_replacement(self):
        chosen = presence_build.select_random_singles(self.SUBSETS, 7, 3)
        expected = random.Random(3).sample(
            sorted(i for i, s in self.SUBSETS.items() if s == "single"), 7
        )
        self.assertEqual(sorted(chosen), sorted(expected))
        self.assertEqual(len(set(chosen)), 7)
        self.assertFalse({"101", "102"} & set(chosen))

    def test_independent_of_file_order_and_reproducible_but_seed_changes_it(self):
        reordered = dict(reversed(list(self.SUBSETS.items())))
        a = presence_build.select_random_singles(self.SUBSETS, 7, 3)
        self.assertEqual(a, presence_build.select_random_singles(reordered, 7, 3))
        self.assertNotEqual(a, presence_build.select_random_singles(self.SUBSETS, 7, 4))

    def test_exclude_removes_snaps_before_the_draw(self):
        taken = {str(i) for i in range(1, 36)}
        self.assertEqual(
            sorted(
                presence_build.select_random_singles(self.SUBSETS, 5, 1, exclude=taken)
            ),
            sorted(str(i) for i in range(36, 41)),
        )

    def test_too_few_snaps_or_a_missing_n_or_seed_is_refused(self):
        for n, seed in ((41, 1), (None, 1), (5, None)):
            with self.assertRaises(SystemExit):
                presence_build.select_random_singles(self.SUBSETS, n, seed)


class StrategySetsTest(unittest.TestCase):
    def test_reads_the_per_photo_cache_like_the_disagreement_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "7.whole.json").write_text(
                json.dumps(
                    record(
                        "whole", 1, [("top", 0, "assigned"), ("bag", None, "unknown")]
                    )
                )
            )
            (root / "7.person_first.json").write_text(
                json.dumps(
                    record(
                        "person_first",
                        1,
                        [("top", 0, "assigned"), ("pants", 0, "assigned")],
                    )
                )
            )
            found = presence_build.strategy_sets(root, ["7"])
        self.assertEqual(
            found["snaps"]["7"]["people"],
            [
                {
                    "person": 0,
                    "whole": ["top"],
                    "person_first": ["pants", "top"],
                    "difference": 1,
                }
            ],
        )

    def test_a_missing_cache_file_names_the_snap(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "7.whole.json").write_text(json.dumps(record("whole", 1, [])))
            with self.assertRaises(SystemExit) as caught:
                presence_build.strategy_sets(root, ["7"])
            self.assertIn("7.person_first.json", str(caught.exception))
            with self.assertRaises(SystemExit) as caught:
                presence_build.strategy_sets(root, ["8"])
            self.assertIn("8.whole.json", str(caught.exception))


class SubsetTest(unittest.TestCase):
    def test_extras_count_as_multi_and_unlisted_default_to_multi(self):
        got = presence_build.subsets_for(
            ["5", "6", "ern-01"],
            {"5": "single", "6": "multi", "ern-01": "single"},
            extra_ids={"ern-01"},
        )
        self.assertEqual(got, {"5": "single", "6": "multi", "ern-01": "multi"})
        self.assertEqual(presence_build.subsets_for(["9"], {}), {"9": "multi"})


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.photos = {}
        for snap in ("5", "12"):
            path = self.root / "images" / snap / "main.jpg"
            path.parent.mkdir(parents=True)
            Image.new("RGB", SHAPE[::-1], (30, 60, 90)).save(path)
            self.photos[snap] = path
        masks = rect_masks(SHAPE, [(0, 200, 0, 100), (0, 200, 100, 200)])
        self.model = FakePersonModel(PEOPLE, SHAPE, masks)

    def build(self, scores=None, photos=None, **options):
        return presence_build.build(
            cache(scores or {"5": 4, "12": 9}),
            photos or self.photos,
            self.model,
            self.out,
            **options,
        )

    def test_writes_photos_masks_data_and_predictions(self):
        self.build()
        data = json.loads((self.out / "data.json").read_text())
        self.assertEqual(len(data["classes"]), 12)
        self.assertEqual(
            set(data["classes"]),
            {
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
            },
        )
        self.assertEqual(sorted(s["snap"] for s in data["snaps"]), ["12", "5"])
        snap = next(s for s in data["snaps"] if s["snap"] == "5")
        self.assertEqual(
            (snap["photo"], snap["width"], snap["height"]), ("photos/5.jpg", 200, 200)
        )
        self.assertEqual([p["index"] for p in snap["people"]], [0, 1])
        self.assertEqual(set(snap), {"snap", "photo", "width", "height", "people"})
        self.assertEqual(snap["people"][1]["mask"], "masks/5-person1.png")
        self.assertEqual(snap["people"][1]["box"], [100.0, 0.0, 200.0, 200.0])
        with Image.open(self.out / "masks/5-person0.png") as mask:
            self.assertEqual(mask.mode, "RGBA")
            self.assertEqual(mask.getpixel((10, 10)), (255, 255, 255, 255))
            self.assertEqual(mask.getpixel((150, 10))[3], 0)
        self.assertTrue((self.out / "photos/12.jpg").is_file())

    def test_the_return_value_is_the_snap_ids_built(self):
        self.assertEqual(sorted(self.build()), ["12", "5"])

    def test_predictions_are_per_strategy_and_person_and_kept_apart(self):
        self.build()
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(
            predictions["5"],
            {
                "whole": {"0": ["top"], "1": ["pants"]},
                "person_first": {"0": ["bag", "top"], "1": ["pants"]},
            },
        )

    def test_a_person_missing_from_a_strategy_gets_an_empty_list(self):
        sets = {
            "5": [
                {
                    "person": 0,
                    "whole": ["top"],
                    "person_first": ["top"],
                    "difference": 0,
                }
            ]
        }
        presence_build.build(
            cache({"5": 4}, sets), {"5": self.photos["5"]}, self.model, self.out
        )
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(predictions["5"]["whole"], {"0": ["top"], "1": []})
        self.assertEqual(predictions["5"]["person_first"], {"0": ["top"], "1": []})

    def test_subset_is_recorded_in_predictions_only_never_in_data_json(self):
        self.build(subsets={"5": "single", "12": "multi"})
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(
            (predictions["5"]["subset"], predictions["12"]["subset"]),
            ("single", "multi"),
        )
        self.assertEqual(set(predictions["5"]["whole"]), {"0", "1"})
        for word in ("subset", "single", "multi"):
            self.assertNotIn(word, (self.out / "data.json").read_text())

    def test_the_data_order_is_by_id_whatever_the_strategy_results(self):
        sets = {
            "5": [{"person": 0, "whole": ["top"], "person_first": [], "difference": 1}]
        }
        presence_build.build(
            cache({"5": 4, "12": 9}, sets),
            self.photos,
            self.model,
            self.out,
            subsets={"5": "single", "12": "multi"},
        )
        data = json.loads((self.out / "data.json").read_text())
        self.assertEqual([s["snap"] for s in data["snaps"]], ["12", "5"])

    def test_data_json_is_blind(self):
        scores = {"5": 4321, "12": 9876}
        self.build(scores)
        text = (self.out / "data.json").read_text().lower()
        for word in (
            "score",
            "whole",
            "person_first",
            "disagree",
            "strateg",
            "predict",
            "differ",
            "assigned",
            "4321",
            "9876",
        ):
            self.assertNotIn(word, text)
        for klass in (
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
        ):
            self.assertEqual(
                text.count(f'"{klass}"'), 1, klass
            )  # only in the class list

    def test_snaps_are_listed_by_id_not_by_score(self):
        self.build({"5": 1, "12": 99})
        data = json.loads((self.out / "data.json").read_text())
        self.assertEqual(
            [s["snap"] for s in data["snaps"]], ["12", "5"]
        )  # text order of the ids
        self.build({"5": 99, "12": 1})
        data = json.loads((self.out / "data.json").read_text())
        self.assertEqual([s["snap"] for s in data["snaps"]], ["12", "5"])

    def test_data_json_is_blind_for_a_remaining_batch_and_ordered_by_id(self):
        scores = {"5": 4321, "12": 9876, "3": 1}
        chosen = presence_build.select_snaps(
            cache(scores), select="remaining", exclude={"3"}
        )
        self.build(scores, {snap: self.photos[snap] for snap in chosen})
        text = (self.out / "data.json").read_text().lower()
        for word in (
            "score",
            "whole",
            "person_first",
            "disagree",
            "strateg",
            "predict",
            "remaining",
            "exclude",
            "4321",
            "9876",
        ):
            self.assertNotIn(word, text)
        self.assertEqual([s["snap"] for s in json.loads(text)["snaps"]], ["12", "5"])

    def test_stored_photo_is_upright_without_metadata(self):
        path = self.root / "mine" / "ern-01" / "p.jpeg"
        path.parent.mkdir(parents=True)
        exif = Image.Exif()
        exif[0x0112] = 6
        exif[0x8825] = {1: "N", 2: (40.0, 26.0, 46.0)}
        Image.new("RGB", (100, 200), (200, 10, 10)).save(path, quality=90, exif=exif)
        self.model = FakePersonModel(
            PEOPLE,
            (100, 200),
            rect_masks((100, 200), [(0, 100, 0, 100), (0, 100, 100, 200)]),
        )
        presence_build.build(
            cache({"ern-01": 3}), {"ern-01": path}, self.model, self.out
        )
        with Image.open(self.out / "photos/ern-01.jpg") as stored:
            self.assertEqual(stored.size, (200, 100))
            self.assertEqual(len(stored.getexif()), 0)
        self.assertNotIn(b"GPS", (self.out / "photos/ern-01.jpg").read_bytes())
        snap = json.loads((self.out / "data.json").read_text())["snaps"][0]
        self.assertEqual((snap["width"], snap["height"]), (200, 100))

    def test_refuses_to_overwrite_labels_unless_forced(self):
        self.out.mkdir()
        (self.out / "labels.json").write_text('{"5": {}}')
        with self.assertRaises(SystemExit) as caught:
            self.build()
        self.assertIn("labels.json", str(caught.exception))
        self.assertFalse((self.out / "data.json").exists())
        self.assertEqual((self.out / "labels.json").read_text(), '{"5": {}}')
        self.build(force=True)
        self.assertTrue((self.out / "data.json").is_file())


class FindPhotosTest(unittest.TestCase):
    def test_oceans_and_extra_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "images/7").mkdir(parents=True)
            (root / "images/7/main.jpg").write_bytes(b"x")
            extra = root / "mine/ern-01/IMG.jpeg"
            extra.parent.mkdir(parents=True)
            extra.write_bytes(b"x")
            found = presence_build.find_photos(
                ["7", "ern-01"], root / "images", [extra]
            )
            self.assertEqual(found, {"7": root / "images/7/main.jpg", "ern-01": extra})
            with self.assertRaises(SystemExit) as caught:
                presence_build.find_photos(["7", "ern-02"], root / "images", [extra])
            self.assertIn("ern-02", str(caught.exception))


class CommandLineTest(unittest.TestCase):
    def test_defaults_and_flags(self):
        args = run.parse_args(run.build_parser(), ["presence-build"])
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-presence"))
        self.assertEqual(args.person_conf, 0.3)
        self.assertFalse(args.force)
        args = run.parse_args(
            run.build_parser(), ["presence-build", "--extra-photos", "a.jpg", "--force"]
        )
        self.assertEqual(args.extra_photos, [Path("a.jpg")])
        self.assertTrue(args.force)

    def test_select_and_exclude_flags(self):
        args = run.parse_args(run.build_parser(), ["presence-build"])
        self.assertEqual((args.select, args.n, args.exclude_from), ("top", None, None))
        args = run.parse_args(
            run.build_parser(),
            [
                "presence-build",
                "--exclude-from",
                "a",
                "--exclude-from",
                "b",
                "--select",
                "remaining",
                "--n",
                "4",
            ],
        )
        self.assertEqual(
            (args.select, args.n, args.exclude_from),
            ("remaining", 4, [Path("a"), Path("b")]),
        )

    def test_random_singles_flags(self):
        args = run.parse_args(
            run.build_parser(),
            [
                "presence-build",
                "--select",
                "random-singles",
                "--n",
                "20",
                "--seed",
                "7",
                "--people",
                "p.jsonl",
            ],
        )
        self.assertEqual(
            (args.select, args.n, args.seed, args.people),
            ("random-singles", 20, 7, Path("p.jsonl")),
        )
        self.assertIsNone(run.parse_args(run.build_parser(), ["presence-build"]).seed)

    def test_random_singles_needs_a_seed_and_names_a_missing_cache_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "people.jsonl").write_text(
                "\n".join(json.dumps({"id": i, "subset": "single"}) for i in (1, 2, 3))
            )
            base = [
                "presence-build",
                "--select",
                "random-singles",
                "--n",
                "2",
                "--people",
                str(root / "people.jsonl"),
                "--cache-dir",
                str(root),
                "--out",
                str(root / "out"),
            ]
            with self.assertRaises(SystemExit) as caught:
                run.main(base)
            self.assertIn("seed", str(caught.exception))
            with self.assertRaises(SystemExit) as caught:
                run.main([*base, "--seed", "1"])
            self.assertIn(".whole.json", str(caught.exception))

    def test_refuses_before_loading_any_model(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "labels.json").write_text("{}")
            with self.assertRaises(SystemExit) as caught:
                run.main(["presence-build", "--out", str(out), "--cache-dir", str(out)])
            self.assertIn("labels.json", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
