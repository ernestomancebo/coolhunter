"""OutfitMatcher: the matched garments grouped by person, uncertain ones left unassigned."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np
from coolhunter_core.testing import (
    BoxSegmenter,
    CropSegmenter,
    FakePersonModel,
    MeanColourEmbedder,
    catalog_index,
    rect_masks,
    swatch_rows,
)
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[3] / "ml/experiments/embedder_eval"))
import coolhunter_core.matcher as core_matcher
import run

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)
CATALOG = [
    (1, RED, "Tshirts", "top", "red"),
    (2, BLUE, "Tshirts", "top", "blue"),
    (3, GREEN, "Jeans", "pants", "green"),
    (4, BLUE, "Jeans", "pants", "blue"),
    (5, (200, 100, 0), "Skirts", "skirt", "orange"),
    (6, RED, "Sandals", "footwear", "red"),
    (7, BLUE, "Sandals", "footwear", "blue"),
]
SHAPE = (200, 200)
GOLDEN = Path(__file__).with_name("outfit_golden_whole.json")


class OutfitMatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rows = swatch_rows(root, CATALOG)
        self.embedder = MeanColourEmbedder()
        self.index = catalog_index(self.embedder, self.rows)
        self.photo = root / "photo.png"
        image = np.full((*SHAPE, 3), 128, dtype=np.uint8)
        image[40:100, 10:90] = RED  # left person's top
        image[40:100, 110:190] = BLUE  # right person's top
        image[120:190, 20:80] = GREEN  # left person's pants
        image[120:190, 120:180] = BLUE  # right person's pants
        Image.fromarray(image).save(self.photo)
        self.people = [
            (0, 0, 100, 200, 0.9),
            (100, 0, 200, 200, 0.8),
        ]  # boxes; their masks are the same rectangles

    def outfit(self, detections, people=None, conf=0.3, masks=None):
        segmenter = BoxSegmenter(detections, SHAPE)
        matcher = core_matcher.Matcher.single(
            segmenter, self.embedder, self.index, self.rows
        )
        people = self.people if people is None else people
        if masks is None:
            masks = rect_masks(
                SHAPE,
                [(int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2, _ in people],
            )
        model = FakePersonModel(people, SHAPE, masks)
        return core_matcher.OutfitMatcher(matcher, model, conf), matcher, model

    def two_person_detections(self):
        return [
            (0, 0.9, (40, 100, 10, 90)),
            (0, 0.8, (40, 100, 110, 190)),
            (1, 0.7, (120, 190, 20, 80)),
            (1, 0.6, (120, 190, 120, 180)),
        ]

    def test_two_people_each_get_their_own_top(self):
        outfit, _, model = self.outfit(self.two_person_detections())
        out = outfit.match(self.photo, k=2)
        self.assertEqual(out["photo"], str(self.photo))
        self.assertEqual(out["unassigned"], [])
        self.assertEqual(out["notes"], [])
        self.assertEqual([p["person"]["index"] for p in out["people"]], [0, 1])
        self.assertEqual(out["people"][0]["person"]["box"], [0.0, 0.0, 100.0, 200.0])
        self.assertAlmostEqual(out["people"][1]["person"]["score"], 0.8)
        left, right = out["people"][0]["garments"], out["people"][1]["garments"]
        self.assertEqual([g["class"] for g in left], ["top", "pants"])
        self.assertEqual([g["class"] for g in right], ["top", "pants"])
        self.assertEqual(left[0]["items"][0]["id"], 1)  # red top
        self.assertEqual(right[0]["items"][0]["id"], 2)  # blue top
        self.assertEqual(left[1]["items"][0]["id"], 3)  # green pants
        self.assertEqual(right[1]["items"][0]["id"], 4)  # blue pants
        self.assertEqual(left[0]["region"], "upper")
        self.assertEqual(left[1]["region"], "lower")
        self.assertEqual(left[0]["association"]["status"], "assigned")
        self.assertEqual(left[0]["association"]["person"], 0)
        self.assertEqual(
            set(left[0]["association"]), {"status", "person", "share", "reason"}
        )
        self.assertEqual([g["id"] for g in left], ["0", "2"])
        self.assertNotIn("split_from", left[0])
        self.assertNotIn("instances", left[0])
        self.assertEqual(model.calls[0][1]["conf"], 0.3)
        self.assertTrue(model.calls[0][1]["retina_masks"])

    def test_ambiguous_garment_goes_to_unassigned(self):
        # the people's masks overlap in columns 90-110; a skirt wholly inside the overlap is owned by nobody
        masks = rect_masks(SHAPE, [(0, 200, 0, 110), (0, 200, 90, 200)])
        detections = [(0, 0.9, (40, 100, 10, 90)), (3, 0.8, (130, 180, 92, 108))]
        out = self.outfit(detections, masks=masks)[0].match(self.photo)
        self.assertEqual([g["class"] for g in out["people"][0]["garments"]], ["top"])
        self.assertEqual(
            out["people"][1]["garments"], []
        )  # a person with no garment is still listed
        (skirt,) = out["unassigned"]
        self.assertEqual(
            (skirt["class"], skirt["association"]["status"]), ("skirt", "unknown")
        )
        self.assertIsNone(skirt["association"]["person"])
        self.assertEqual(skirt["association"]["reason"], "no person owns it")
        self.assertEqual(skirt["region"], "lower")
        self.assertIn("items", skirt)

    def test_a_mask_spanning_two_people_becomes_two_garments_with_their_own_crops(self):
        image = np.full((*SHAPE, 3), 128, dtype=np.uint8)
        image[120:190, 60:100] = GREEN  # the part over the left person
        image[120:190, 100:140] = BLUE  # the part over the right person
        Image.fromarray(image).save(self.photo)
        detections = [(1, 0.7, (120, 190, 60, 140))]
        outfit, _, _ = self.outfit(detections)
        before = self.embedder.calls
        out = outfit.match(self.photo, k=1)
        self.assertEqual(
            self.embedder.calls, before + 1
        )  # one batch holding both pieces
        left, right = out["people"][0]["garments"], out["people"][1]["garments"]
        self.assertEqual(out["unassigned"], [])
        self.assertEqual(
            ([g["id"] for g in left], [g["id"] for g in right]), (["0-s0"], ["0-s1"])
        )
        self.assertEqual((left[0]["split_from"], right[0]["split_from"]), ("0", "0"))
        self.assertEqual(
            (left[0]["items"][0]["id"], right[0]["items"][0]["id"]), (3, 4)
        )  # green and blue pants
        self.assertEqual(left[0]["box"], [60, 120, 100, 190])
        self.assertEqual(right[0]["box"], [100, 120, 140, 190])
        self.assertEqual(left[0]["association"]["status"], "assigned")

    def test_paired_footwear_of_one_person_is_one_item(self):
        shoes = [
            (4, 0.6, (165, 199, 50, 85)),
            (4, 0.9, (165, 199, 10, 45)),
            (4, 0.8, (165, 199, 120, 155)),
        ]
        out = self.outfit(shoes)[0].match(self.photo)
        self.assertEqual(out["unassigned"], [])
        (pair,) = out["people"][0]["garments"]
        self.assertEqual((pair["class"], pair["instances"]), ("footwear", 2))
        self.assertEqual(
            pair["instance_boxes"], [[10, 165, 45, 199], [50, 165, 85, 199]]
        )  # most confident first
        self.assertEqual(pair["box"], [10, 165, 45, 199])
        self.assertAlmostEqual(pair["score"], 0.9, places=5)
        self.assertEqual(pair["association"]["status"], "assigned")
        (single,) = out["people"][1][
            "garments"
        ]  # the other person's shoe is a separate item
        self.assertEqual((single["class"], single["instances"]), ("footwear", 1))
        self.assertEqual(len(single["instance_boxes"]), 1)

    def test_paired_footwear_retrieves_from_the_most_confident_crop(self):
        image = np.full((*SHAPE, 3), 128, dtype=np.uint8)
        image[165:199, 10:45] = RED
        image[165:199, 50:85] = BLUE
        Image.fromarray(image).save(self.photo)
        out = self.outfit([(4, 0.6, (165, 199, 50, 85)), (4, 0.9, (165, 199, 10, 45))])[
            0
        ].match(self.photo, k=1)
        self.assertEqual(
            out["people"][0]["garments"][0]["items"][0]["id"], 6
        )  # the red one, the 0.9 instance

    def test_duplicate_keeps_items_and_the_person_index(self):
        detections = [(0, 0.9, (40, 100, 10, 90)), (0, 0.5, (45, 95, 15, 85))]
        out = self.outfit(detections)[0].match(self.photo, k=1)
        self.assertEqual(len(out["people"][0]["garments"]), 1)
        (dup,) = out["unassigned"]
        self.assertEqual(
            (dup["association"]["status"], dup["association"]["person"]),
            ("duplicate", 0),
        )
        self.assertEqual(len(dup["items"]), 1)

    def test_distinct_same_class_items_are_separate_garments_of_the_person(self):
        detections = [
            (1, 0.9, (120, 190, 5, 45)),
            (1, 0.6, (120, 190, 55, 99)),
        ]  # side by side: two distinct pants
        out = self.outfit(detections)[0].match(self.photo, k=1)
        garments = out["people"][0]["garments"]
        self.assertEqual([g["class"] for g in garments], ["pants", "pants"])
        self.assertEqual(
            [g["association"]["status"] for g in garments], ["assigned", "assigned"]
        )
        self.assertNotIn("instances", garments[0])
        self.assertTrue(all(len(g["items"]) == 1 for g in garments))
        self.assertEqual(out["unassigned"], [])

    def test_every_instance_is_searched_but_plain_match_keeps_one_per_class(self):
        detections = self.two_person_detections()
        outfit, matcher, _ = self.outfit(detections)
        outfit_out = outfit.match(self.photo)
        self.assertEqual(sum(len(p["garments"]) for p in outfit_out["people"]), 4)
        self.assertNotIn("instances", outfit_out["people"][0]["garments"][0])
        plain = matcher.match(self.photo)
        self.assertEqual(set(plain), {"photo", "garments"})
        self.assertEqual([g["class"] for g in plain["garments"]], ["top", "pants"])
        self.assertAlmostEqual(plain["garments"][0]["score"], 0.9, places=5)
        self.assertAlmostEqual(plain["garments"][1]["score"], 0.7, places=5)
        for garment in plain["garments"]:
            self.assertNotIn("association", garment)
            self.assertNotIn("region", garment)

    def test_no_people(self):
        out = self.outfit(self.two_person_detections(), people=[])[0].match(self.photo)
        self.assertEqual(out["people"], [])
        self.assertEqual(len(out["unassigned"]), 4)
        self.assertTrue(
            all(g["association"]["status"] == "unknown" for g in out["unassigned"])
        )
        self.assertEqual(len(out["notes"]), 1)
        self.assertIn("no person", out["notes"][0])

    def test_no_garments(self):
        out = self.outfit([])[0].match(self.photo)
        self.assertEqual([p["garments"] for p in out["people"]], [[], []])
        self.assertEqual(out["unassigned"], [])

    def test_json_serialisable(self):
        outfit, _, _ = self.outfit(self.two_person_detections())
        out = outfit.match(self.photo)
        self.assertEqual(json.loads(json.dumps(out)), out)

    def normalised(self, out):
        out = json.loads(json.dumps(out))
        out["photo"] = "PHOTO"
        for garment in [g for p in out["people"] for g in p["garments"]] + out[
            "unassigned"
        ]:
            for item in garment["items"]:
                item["path"] = "PATH"
        return out

    def test_default_strategy_output_is_unchanged(self):
        # golden output recorded from the code before the strategy switch existed
        detections = self.two_person_detections() + [
            (0, 0.5, (45, 95, 15, 85)),
            (4, 0.6, (165, 199, 50, 85)),
        ]
        outfit, matcher, _ = self.outfit(detections)
        out = outfit.match(self.photo, k=2)
        self.assertEqual(outfit.strategy, "whole")
        self.assertEqual(self.normalised(out), json.loads(GOLDEN.read_text()))
        self.assertEqual(
            matcher.segmenter.calls, 1
        )  # one segmentation of the whole photo

    def test_unknown_strategy_is_refused(self):
        with self.assertRaises(ValueError):
            core_matcher.OutfitMatcher(None, None, strategy="sideways")

    def test_person_first_segments_each_person_crop_and_groups_by_person(self):
        responses = [
            [(0, 0.9, (40, 100, 10, 90))],
            [(0, 0.8, (40, 100, 10, 90)), (1, 0.7, (120, 190, 20, 80))],
        ]
        # crops: person 0 x 0-110 (box 0-100 padded, clamped), person 1 x 90-200
        segmenter = CropSegmenter(responses, SHAPE)
        matcher = core_matcher.Matcher.single(
            segmenter, self.embedder, self.index, self.rows
        )
        masks = rect_masks(SHAPE, [(0, 200, 0, 100), (0, 200, 100, 200)])
        outfit = core_matcher.OutfitMatcher(
            matcher, FakePersonModel(self.people, SHAPE, masks), strategy="person_first"
        )
        out = outfit.match(self.photo, k=1)
        self.assertEqual(out["notes"], [])
        self.assertEqual(len(segmenter.calls), 2)
        left, right = out["people"][0]["garments"], out["people"][1]["garments"]
        self.assertEqual([g["class"] for g in left], ["top"])
        self.assertEqual([g["class"] for g in right], ["top", "pants"])
        self.assertEqual(left[0]["association"]["person"], 0)
        self.assertEqual(right[0]["association"]["person"], 1)

    def test_person_first_with_nobody_falls_back_and_notes_it(self):
        segmenter = CropSegmenter([[(0, 0.9, (40, 100, 10, 90))]], SHAPE)
        matcher = core_matcher.Matcher.single(
            segmenter, self.embedder, self.index, self.rows
        )
        outfit = core_matcher.OutfitMatcher(
            matcher, FakePersonModel([], SHAPE), strategy="person_first"
        )
        out = outfit.match(self.photo)
        self.assertEqual(len(out["unassigned"]), 1)
        self.assertEqual(len(out["notes"]), 2)
        self.assertTrue(any("whole-photo segmentation used" in n for n in out["notes"]))
        self.assertEqual(json.loads(json.dumps(out)), out)


class OutfitCommandTest(unittest.TestCase):
    def test_outfit_flag_prints_the_outfit_and_plain_match_is_untouched(self):
        result = {
            "photo": "p.jpg",
            "people": [],
            "unassigned": [],
            "notes": ["no person detected"],
        }
        with TemporaryDirectory() as tmp:
            photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
            photo.write_bytes(b"x")
            weights.write_bytes(b"x")
            outfit = mock.Mock()
            outfit.match.return_value = result
            out = io.StringIO()
            with (
                mock.patch(
                    "coolhunter_core.matcher.OutfitMatcher.from_paths",
                    return_value=outfit,
                ) as from_paths,
                mock.patch("coolhunter_core.matcher.Matcher.from_paths") as plain,
                contextlib.redirect_stdout(out),
            ):
                run.main(
                    [
                        "match",
                        "--photo",
                        str(photo),
                        "--k",
                        "3",
                        "--segmenter",
                        str(weights),
                        "--outfit",
                    ]
                )
        self.assertEqual(json.loads(out.getvalue()), result)
        outfit.match.assert_called_once_with(photo, 3)
        plain.assert_not_called()
        self.assertEqual(from_paths.call_args.args[4], "yolo11n-seg.pt")

    def test_strategy_is_passed_to_the_outfit_matcher_and_defaults_to_whole(self):
        for extra, expected in (
            ([], "whole"),
            (["--strategy", "person_first"], "person_first"),
        ):
            with TemporaryDirectory() as tmp:
                photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
                photo.write_bytes(b"x")
                weights.write_bytes(b"x")
                outfit = mock.Mock()
                outfit.match.return_value = {}
                with (
                    mock.patch(
                        "coolhunter_core.matcher.OutfitMatcher.from_paths",
                        return_value=outfit,
                    ) as from_paths,
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    run.main(
                        [
                            "match",
                            "--photo",
                            str(photo),
                            "--segmenter",
                            str(weights),
                            "--outfit",
                            *extra,
                        ]
                    )
            self.assertEqual(from_paths.call_args.kwargs["strategy"], expected)

    def test_strategy_needs_outfit(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            with (
                self.assertRaises(SystemExit),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                run.parse_args(
                    run.build_parser(),
                    ["match", "--photo", str(photo), "--strategy", "person_first"],
                )

    def test_flag_defaults_off(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            args = run.build_parser().parse_args(["match", "--photo", str(photo)])
        self.assertFalse(args.outfit)


if __name__ == "__main__":
    unittest.main()
