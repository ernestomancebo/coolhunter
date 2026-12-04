"""outfit-build: photos, masks, the page's data.json (no predictions in it) and predictions.json from fake models."""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

import numpy as np
from coolhunter_core.testing import (
    BoxSegmenter,
    CropSegmenter,
    FakePersonModel,
    rect_masks,
)
from PIL import Image, ImageOps

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly")]
import outfit_build
import run

SHAPE = (200, 200)
PEOPLE = [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)]
# (class id, score, (top, bottom, left, right)); ids 0 top, 1 pants, 2 dress, 3 skirt
DETECTIONS = [
    (0, 0.9, (40, 100, 10, 90)),
    (0, 0.8, (40, 100, 110, 190)),
    (1, 0.7, (120, 190, 20, 80)),
    (0, 0.5, (45, 95, 15, 85)),
    (3, 0.4, (130, 180, 60, 140)),
]


class OutfitBuildTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.photos = []
        for snap in ("12", "5"):
            folder = self.root / "images" / snap
            folder.mkdir(parents=True)
            Image.new("RGB", (SHAPE[1], SHAPE[0]), (30, 60, 90)).save(
                folder / "main.jpg"
            )
            self.photos.append(folder / "main.jpg")
        self.out = self.root / "out"

    def build(self, detections=DETECTIONS, people=PEOPLE, photos=None, **options):
        segmenter = BoxSegmenter(detections, SHAPE)
        persons = FakePersonModel(
            people,
            SHAPE,
            rect_masks(
                SHAPE,
                [(int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2, _ in people],
            ),
        )
        count = outfit_build.build(
            self.photos if photos is None else photos,
            segmenter,
            persons,
            self.out,
            **options,
        )
        return count, segmenter, persons

    def data(self):
        return json.loads((self.out / "data.json").read_text())

    def test_layout_and_schema(self):
        count, segmenter, persons = self.build()
        self.assertEqual(count, 2)
        self.assertEqual(segmenter.calls, 2)
        self.assertEqual(len(persons.calls), 2)
        data = self.data()
        self.assertEqual(set(data), {"snaps"})
        self.assertEqual(
            [s["snap"] for s in data["snaps"]], ["12", "5"]
        )  # the order given
        snap = data["snaps"][0]
        self.assertEqual(
            set(snap), {"snap", "photo", "width", "height", "people", "garments"}
        )
        self.assertEqual(
            (snap["photo"], snap["width"], snap["height"]), ("photos/12.jpg", 200, 200)
        )
        self.assertEqual(
            snap["people"],
            [
                {
                    "index": 0,
                    "box": [0.0, 0.0, 100.0, 200.0],
                    "mask": "masks/12-person0.png",
                },
                {
                    "index": 1,
                    "box": [100.0, 0.0, 200.0, 200.0],
                    "mask": "masks/12-person1.png",
                },
            ],
        )
        # the skirt spans both people: it is labelled as one piece per person, never as the whole mask
        ids = ["12-0", "12-1", "12-2", "12-3", "12-4-s0", "12-4-s1"]
        self.assertEqual([g["garment_id"] for g in snap["garments"]], ids)
        self.assertEqual(
            [g["class"] for g in snap["garments"]],
            ["top", "top", "pants", "top", "skirt", "skirt"],
        )
        for garment in snap["garments"]:
            self.assertEqual(set(garment), {"garment_id", "class", "mask", "box"})
            self.assertEqual(garment["mask"], f"masks/{garment['garment_id']}.png")
            self.assertTrue((self.out / garment["mask"]).is_file())
        self.assertEqual(snap["garments"][4]["box"], [60, 130, 100, 180])
        self.assertEqual(snap["garments"][5]["box"], [100, 130, 140, 180])
        self.assertEqual(snap["garments"][0]["box"], [10, 40, 90, 100])
        self.assertEqual(
            (self.out / "photos/12.jpg").read_bytes(), self.photos[0].read_bytes()
        )

    def test_masks_overlay_exactly_the_garment(self):
        self.build()
        with Image.open(self.out / "masks/12-0.png") as handle:
            self.assertEqual(handle.mode, "RGBA")
            alpha = np.asarray(handle)[..., 3]
        expected = np.zeros(SHAPE, dtype=bool)
        expected[40:100, 10:90] = True
        np.testing.assert_array_equal(alpha > 0, expected)

    def test_person_masks_are_written_white_at_photo_resolution(self):
        self.build()
        with Image.open(self.out / "masks/12-person1.png") as handle:
            self.assertEqual((handle.mode, handle.size), ("RGBA", (200, 200)))
            pixels = np.asarray(handle)
        expected = np.zeros(SHAPE, dtype=bool)
        expected[0:200, 100:200] = True
        np.testing.assert_array_equal(pixels[..., 3] > 0, expected)
        self.assertTrue((pixels[expected][:, :3] == 255).all())

    def test_split_pieces_are_masked_to_their_person(self):
        self.build()
        with Image.open(self.out / "masks/12-4-s0.png") as handle:
            alpha = np.asarray(handle)[..., 3]
        expected = np.zeros(SHAPE, dtype=bool)
        expected[130:180, 60:100] = True
        np.testing.assert_array_equal(alpha > 0, expected)

    def build_bag(self, **options):
        class BagSegmenter(BoxSegmenter):
            names = MappingProxyType({0: "bag"})

        people = [(0, 0, 100, 200, 0.9)]
        segmenter = BagSegmenter(
            [(0, 0.9, (80, 120, 104, 130))], SHAPE
        )  # hangs 4 px outside the person
        persons = FakePersonModel(people, SHAPE, rect_masks(SHAPE, [(0, 200, 0, 100)]))
        outfit_build.build(self.photos[:1], segmenter, persons, self.out, **options)
        return json.loads((self.out / "predictions.json").read_text())["12-0"]

    def test_proximity_is_on_by_default_and_kept_out_of_data_json(self):
        prediction = self.build_bag()
        self.assertEqual((prediction["status"], prediction["person"]), ("assigned", 0))
        self.assertAlmostEqual(prediction["distance"], 0.02)
        self.assertNotIn("distance", (self.out / "data.json").read_text())

    def test_proximity_can_be_switched_off(self):
        prediction = self.build_bag(proximity=False)
        self.assertEqual(
            (prediction["status"], prediction["person"]), ("unknown", None)
        )
        self.assertNotIn("distance", prediction)

    def test_person_first_strategy_segments_each_person_crop(self):
        persons = FakePersonModel(
            PEOPLE, SHAPE, rect_masks(SHAPE, [(0, 200, 0, 100), (0, 200, 100, 200)])
        )
        # person 0's crop is x 0-110, person 1's is x 90-200 (both full height)
        segmenter = CropSegmenter(
            [[(0, 0.9, (40, 100, 10, 90))], [(1, 0.7, (120, 190, 20, 80))]] * 2, SHAPE
        )
        outfit_build.build(
            self.photos[:1], segmenter, persons, self.out, strategy="person_first"
        )
        self.assertEqual(len(segmenter.calls), 2)
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(
            {k: (v["person"], v["status"]) for k, v in predictions.items()},
            {"12-0": (0, "assigned"), "12-1": (1, "assigned")},
        )

    def test_default_strategy_is_whole(self):
        _, segmenter, _ = self.build()
        self.assertEqual(segmenter.calls, 2)  # one whole-photo segmentation per snap

    def test_data_json_holds_no_prediction(self):
        self.build()
        text = (self.out / "data.json").read_text()
        for word in (
            "status",
            "share",
            "reason",
            "unknown",
            "duplicate",
            '"person"',
            "assigned",
            "split_from",
        ):
            self.assertNotIn(word, text)

    def test_predictions_come_from_associate_and_dedupe(self):
        self.build()
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(len(predictions), 12)
        self.assertEqual(
            set(predictions["12-0"]), {"person", "status", "share", "split_from"}
        )
        self.assertEqual(
            (predictions["12-0"]["person"], predictions["12-0"]["status"]),
            (0, "assigned"),
        )
        self.assertEqual(
            (predictions["12-1"]["person"], predictions["12-1"]["status"]),
            (1, "assigned"),
        )
        self.assertEqual(
            (predictions["12-2"]["person"], predictions["12-2"]["status"]),
            (0, "assigned"),
        )
        # the weaker top inside the first person's mask is labelled too, and flagged duplicate
        self.assertEqual(
            (predictions["12-3"]["person"], predictions["12-3"]["status"]),
            (0, "duplicate"),
        )
        self.assertIsNone(predictions["12-0"]["split_from"])
        # the skirt spanning both people is split into one assigned piece per person
        self.assertNotIn("12-4", predictions)
        self.assertEqual(
            [
                (
                    predictions[f"12-4-s{n}"]["person"],
                    predictions[f"12-4-s{n}"]["status"],
                    predictions[f"12-4-s{n}"]["split_from"],
                )
                for n in (0, 1)
            ],
            [(0, "assigned", "12-4"), (1, "assigned", "12-4")],
        )
        self.assertAlmostEqual(predictions["12-0"]["share"], 1.0)

    def test_paired_instances_are_labelled_individually_and_not_flagged(self):
        shoes = [(4, 0.9, (165, 199, 10, 45)), (4, 0.6, (165, 199, 50, 85))]
        self.build(detections=shoes)
        snap = self.data()["snaps"][0]
        self.assertEqual([g["garment_id"] for g in snap["garments"]], ["12-0", "12-1"])
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(
            [predictions[g]["status"] for g in ("12-0", "12-1")],
            ["assigned", "assigned"],
        )

    def test_refuses_to_overwrite_labels_unless_forced(self):
        self.build()
        (self.out / "assignments.json").write_text('{"12-0": 0}')
        with self.assertRaises(SystemExit) as caught:
            self.build()
        self.assertIn("assignments.json", str(caught.exception))
        self.assertIn("move", str(caught.exception))
        self.assertEqual((self.out / "assignments.json").read_text(), '{"12-0": 0}')
        self.assertEqual(self.build(force=True)[0], 2)

    def test_no_people_and_no_garments(self):
        self.build(people=[])
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual({p["status"] for p in predictions.values()}, {"unknown"})
        self.assertEqual(self.data()["snaps"][0]["people"], [])
        self.build(detections=[])
        self.assertEqual(json.loads((self.out / "predictions.json").read_text()), {})
        self.assertEqual(self.data()["snaps"][0]["garments"], [])

    def test_rebuild_replaces_old_masks_and_photos(self):
        self.build()
        self.build(photos=self.photos[:1])
        self.assertEqual([s["snap"] for s in self.data()["snaps"]], ["12"])
        self.assertFalse((self.out / "photos/5.jpg").exists())

    def test_select_snaps(self):
        subsets = {"12": "multi", "5": "single", "7": "none"}
        picked = outfit_build.select_snaps(self.root / "images", subsets, "multi")
        self.assertEqual([p.parent.name for p in picked], ["12"])
        self.assertEqual(
            [
                p.parent.name
                for p in outfit_build.select_snaps(self.root / "images", subsets, "all")
            ],
            ["5", "12"],
        )
        with self.assertRaises(SystemExit) as caught:
            outfit_build.select_snaps(self.root / "images", {"12": "multi"}, "single")
        self.assertIn("5", str(caught.exception))

    def test_command_refuses_before_loading_models(self):
        self.out.mkdir()
        (self.out / "assignments.json").write_text("{}")
        weights = self.root / "w.pt"
        weights.write_bytes(b"x")
        with self.assertRaises(SystemExit) as caught:
            run.main(
                [
                    "outfit-build",
                    "--subset",
                    "all",
                    "--out",
                    str(self.out),
                    "--segmenter",
                    str(weights),
                    "--photos-dir",
                    str(self.root / "images"),
                ]
            )
        self.assertIn("assignments.json", str(caught.exception))
        self.assertFalse((self.out / "data.json").exists())

    def test_command_line(self):
        args = run.parse_args(run.build_parser(), ["outfit-build"])
        self.assertEqual(args.subset, "multi")
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit"))
        args = run.parse_args(
            run.build_parser(), ["outfit-build", "--subset", "single"]
        )
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit-single"))
        args = run.parse_args(
            run.build_parser(), ["outfit-build", "--subset", "all", "--out", "x"]
        )
        self.assertEqual(args.out, Path("x"))
        self.assertFalse(args.force)
        self.assertEqual(args.person_weights, "yolo11n-seg.pt")
        self.assertTrue(
            run.parse_args(run.build_parser(), ["outfit-build", "--force"]).force
        )
        self.assertEqual(args.strategy, "whole")
        args = run.parse_args(
            run.build_parser(), ["outfit-build", "--strategy", "person_first"]
        )
        self.assertEqual(
            args.out, Path("ml/datasets/embedder-eval-outfit-person-first")
        )
        args = run.parse_args(
            run.build_parser(),
            ["outfit-build", "--strategy", "person_first", "--subset", "single"],
        )
        self.assertEqual(
            args.out, Path("ml/datasets/embedder-eval-outfit-single-person-first")
        )


class ExtraPhotosTest(unittest.TestCase):
    """--extra-photos: append the given photos to an existing outfit-build folder without touching anything in it."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        photos = []
        for snap in ("12", "5"):
            folder = self.root / "images" / snap
            folder.mkdir(parents=True)
            Image.new("RGB", SHAPE[::-1], (30, 60, 90)).save(folder / "main.jpg")
            photos.append(folder / "main.jpg")
        self.models()
        outfit_build.build(photos, *self.fakes, self.out)
        (self.out / "assignments.json").write_text('{"12-0": 0}')
        self.extra = self.make_extra(
            "ern-01", size=(200, 100)
        )  # stored size 200 wide x 100 tall

    def models(self, detections=DETECTIONS):
        segmenter = BoxSegmenter(detections, SHAPE)
        persons = FakePersonModel(
            PEOPLE, SHAPE, rect_masks(SHAPE, [(0, 200, 0, 100), (0, 200, 100, 200)])
        )
        self.fakes = (segmenter, persons)

    def make_extra(self, folder, size=(200, 100), orientation=None, gps=False):
        path = self.root / "mine" / folder / "photo.jpeg"
        path.parent.mkdir(parents=True, exist_ok=True)
        exif = Image.Exif()
        if orientation:
            exif[0x0112] = orientation
        if gps:
            exif[0x8825] = {1: "N", 2: (40.0, 26.0, 46.0)}
        Image.new("RGB", size, (200, 10, 10)).save(path, quality=90, exif=exif)
        return path

    def snapshot(self):
        return {
            str(p.relative_to(self.out)): p.read_bytes()
            for p in sorted(self.out.rglob("*"))
            if p.is_file()
        }

    def append(self, photos=None, **options):
        return outfit_build.build_extra(
            [self.extra] if photos is None else photos, *self.fakes, self.out, **options
        )

    def test_append_keeps_existing_entries_and_files(self):
        before = self.snapshot()
        data_before = json.loads((self.out / "data.json").read_text())
        predictions_before = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(self.append([self.extra]), ["ern-01"])
        after = self.snapshot()
        for name, content in before.items():
            if name not in ("data.json", "predictions.json"):
                self.assertEqual(after[name], content, name)
        self.assertEqual(after["assignments.json"], b'{"12-0": 0}')
        data = json.loads((self.out / "data.json").read_text())
        self.assertEqual(data["snaps"][:2], data_before["snaps"])
        self.assertEqual([s["snap"] for s in data["snaps"]], ["12", "5", "ern-01"])
        predictions = json.loads((self.out / "predictions.json").read_text())
        for key, value in predictions_before.items():
            self.assertEqual(predictions[key], value)
        self.assertEqual(
            {k for k in predictions if k.startswith("ern-01-")},
            {
                "ern-01-0",
                "ern-01-1",
                "ern-01-2",
                "ern-01-3",
                "ern-01-4-s0",
                "ern-01-4-s1",
            },
        )
        new = data["snaps"][2]
        self.assertEqual(
            (new["photo"], new["width"], new["height"]), ("photos/ern-01.jpg", 200, 100)
        )
        self.assertEqual(
            [p["mask"] for p in new["people"]],
            ["masks/ern-01-person0.png", "masks/ern-01-person1.png"],
        )
        self.assertTrue((self.out / "masks/ern-01-4-s1.png").is_file())

    def test_appended_snap_is_blind(self):
        self.append()
        text = (self.out / "data.json").read_text()
        for word in (
            "status",
            "share",
            "reason",
            "unknown",
            "duplicate",
            '"person"',
            "assigned",
            "split_from",
        ):
            self.assertNotIn(word, text)

    def test_refuses_an_existing_snap_id_and_writes_nothing(self):
        clash = self.make_extra("12")
        before = self.snapshot()
        with self.assertRaises(SystemExit) as caught:
            self.append([clash])
        self.assertIn("12", str(caught.exception))
        self.assertEqual(self.snapshot(), before)

    def test_refuses_without_a_normal_build_first(self):
        for name in ("data.json", "predictions.json"):
            (self.out / name).unlink()
            with self.assertRaises(SystemExit) as caught:
                self.append()
            self.assertIn("outfit-build", str(caught.exception))
            (self.out / name).write_text(
                '{"snaps": []}' if name == "data.json" else "{}"
            )
        self.assertFalse((self.out / "photos/ern-01.jpg").exists())

    def test_refuses_two_extras_with_the_same_folder_name(self):
        other = self.root / "elsewhere" / "ern-01" / "b.jpeg"
        other.parent.mkdir(parents=True)
        Image.new("RGB", (50, 50)).save(other)
        before = self.snapshot()
        with self.assertRaises(SystemExit) as caught:
            self.append([self.extra, other])
        self.assertIn("ern-01", str(caught.exception))
        self.assertEqual(self.snapshot(), before)

    def test_stored_copy_is_upright_and_has_no_metadata(self):
        photo = self.make_extra(
            "ern-02", size=(100, 200), orientation=6, gps=True
        )  # displayed rotated: 200 wide x 100 tall
        with Image.open(photo) as handle:
            self.assertIn(0x8825, handle.getexif())
        self.append([photo])
        with Image.open(self.out / "photos/ern-02.jpg") as stored:
            self.assertEqual(stored.format, "JPEG")
            self.assertEqual(stored.size, (200, 100))
            self.assertEqual(len(stored.getexif()), 0)
            self.assertNotIn("exif", stored.info)
        self.assertNotIn(b"GPS", (self.out / "photos/ern-02.jpg").read_bytes())
        snap = json.loads((self.out / "data.json").read_text())["snaps"][-1]
        self.assertEqual((snap["width"], snap["height"]), (200, 100))
        self.assertEqual(ImageOps.exif_transpose(Image.open(photo)).size, (200, 100))

    def test_detectors_run_on_the_stored_copy(self):
        seen = []
        segmenter, persons = self.fakes
        predict = segmenter.predict
        segmenter.predict = lambda source, **kwargs: (
            seen.append(source) or predict(source, **kwargs)
        )
        person_predict = persons.predict
        persons.predict = lambda source, **kwargs: (
            seen.append(source) or person_predict(source, **kwargs)
        )
        self.append()
        self.assertEqual(
            [Path(p) for p in seen], [self.out / "photos/ern-01.jpg"] * 2
        )  # the people, then the garments

    def test_writes_are_atomic_and_leave_no_temp_files(self):
        replaced = []
        real = os.replace
        os.replace = lambda src, dst: (replaced.append(Path(dst).name), real(src, dst))[
            1
        ]
        self.addCleanup(setattr, os, "replace", real)
        self.append()
        self.assertEqual(sorted(replaced), ["data.json", "predictions.json"])
        self.assertEqual(
            sorted(p.name for p in self.out.iterdir()),
            ["assignments.json", "data.json", "masks", "photos", "predictions.json"],
        )

    def test_command_line_and_refusal_before_loading_models(self):
        args = run.parse_args(
            run.build_parser(), ["outfit-build", "--extra-photos", "a.jpg", "b.jpg"]
        )
        self.assertEqual(args.extra_photos, [Path("a.jpg"), Path("b.jpg")])
        self.assertIsNone(
            run.parse_args(run.build_parser(), ["outfit-build"]).extra_photos
        )
        weights = self.root / "w.pt"
        weights.write_bytes(b"x")
        (self.out / "data.json").unlink()
        with self.assertRaises(SystemExit) as caught:
            run.main(
                [
                    "outfit-build",
                    "--out",
                    str(self.out),
                    "--segmenter",
                    str(weights),
                    "--extra-photos",
                    str(self.extra),
                ]
            )
        self.assertIn("outfit-build", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
