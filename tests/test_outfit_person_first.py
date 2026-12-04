"""Person-first segmentation: crop each person, segment the crop, map back, associate once, keep a crop's own people."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from coolhunter_core.testing import CropSegmenter, FakePersonModel, rect_masks
from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [
    str(ROOT / "embedder_eval"),
    str(ROOT / "outfit_assembly"),
    str(ROOT / "oceans_snaps"),
]
import person_first
from person_masks import person_masks
from queries import segmenter_queries

SHAPE = (200, 300)  # height, width
TOP, PANTS, FOOTWEAR, BAG = 0, 1, 4, 5


def mask_of(rect, shape=SHAPE):
    (mask,) = rect_masks(shape, [rect])
    return mask


class CropBoxTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(
            (
                person_first.PERSON_PAD,
                person_first.MIN_PERSON_SIDE,
                person_first.MAX_PEOPLE,
            ),
            (0.10, 64, 8),
        )
        self.assertEqual(person_first.STRATEGIES, ("whole", "person_first"))

    def test_pads_a_fraction_of_the_box_on_each_side(self):
        self.assertEqual(
            person_first.crop_box([100, 50, 200, 150], 0.10, (400, 400)),
            (90, 40, 210, 160),
        )

    def test_clamps_to_the_photo(self):
        self.assertEqual(
            person_first.crop_box([0, 10, 100, 190], 0.10, SHAPE), (0, 0, 110, 200)
        )
        self.assertEqual(
            person_first.crop_box([200, 10, 300, 190], 0.10, SHAPE), (190, 0, 300, 200)
        )


class PersonFirstTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.photo = Path(tmp.name) / "photo.png"
        Image.new("RGB", (SHAPE[1], SHAPE[0]), (128, 128, 128)).save(self.photo)

    def people(self, boxes, rects=None):
        """People from (x1, y1, x2, y2) boxes; masks are the boxes unless `rects` (top, bottom, left, right) are given."""
        rects = rects or [
            (int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2 in boxes
        ]
        model = FakePersonModel(
            [(*b, 0.9) for b in boxes], SHAPE, rect_masks(SHAPE, rects)
        )
        return person_masks(model, self.photo)

    def run_b(self, responses, people, **options):
        segmenter = CropSegmenter(responses, SHAPE)
        entries, notes = person_first.segment_photo(
            "person_first", segmenter, self.photo, people, **options
        )
        return entries, notes, segmenter

    def test_each_person_is_segmented_on_their_own_padded_crop_and_mapped_back(self):
        people = self.people([(20, 10, 120, 190), (180, 20, 280, 190)])
        # person 0's crop starts at x 10, y 0; person 1's at x 170, y 3
        entries, notes, segmenter = self.run_b(
            [[(TOP, 0.9, (40, 100, 15, 85))], [(PANTS, 0.7, (120, 180, 20, 80))]],
            people,
        )
        self.assertEqual(notes, [])
        self.assertEqual(
            [(c[0].width, c[0].height) for c in segmenter.calls],
            [(120, 200), (120, 197)],
        )
        self.assertTrue(
            all(c[1]["retina_masks"] and c[1]["conf"] == 0.25 for c in segmenter.calls)
        )
        self.assertEqual(
            [(e["class"], e["person"], e["status"]) for e in entries],
            [("top", 0, "assigned"), ("pants", 1, "assigned")],
        )
        np.testing.assert_array_equal(entries[0]["mask"], mask_of((40, 100, 25, 95)))
        np.testing.assert_array_equal(entries[1]["mask"], mask_of((123, 183, 190, 250)))

    def test_entries_have_the_keys_of_the_whole_photo_entries(self):
        people = self.people([(20, 10, 120, 190)])
        entries, _, _ = self.run_b([[(TOP, 0.9, (40, 100, 15, 85))]], people)
        whole, _ = person_first.segment_photo(
            "whole",
            CropSegmenter([[(TOP, 0.9, (40, 100, 25, 95))]], SHAPE),
            self.photo,
            people,
        )
        self.assertEqual(set(entries[0]), set(whole[0]))
        self.assertEqual(
            {k: v for k, v in entries[0].items() if k != "mask"},
            {k: v for k, v in whole[0].items() if k != "mask"},
        )

    def test_a_neighbours_garment_seen_in_the_crop_is_dropped_and_their_own_crop_gives_it(
        self,
    ):
        # boxes overlap in columns 120-140; masks do not. Person 1's pants (cols 140-200) show in crop 0 up to col 152.
        people = self.people(
            [(20, 10, 140, 190), (120, 10, 240, 190)],
            [(10, 190, 20, 130), (10, 190, 135, 240)],
        )
        entries, _, _ = self.run_b(
            [
                [
                    (TOP, 0.9, (40, 100, 20, 80)),
                    (PANTS, 0.95, (120, 190, 132, 144)),
                ],  # crop 0 starts at x 8
                [(PANTS, 0.6, (120, 190, 32, 92))],
            ],  # crop 1 starts at x 108: its pants are cols 140-200
            people,
        )
        self.assertEqual(
            [(e["class"], e["person"], e["status"]) for e in entries],
            [("top", 0, "assigned"), ("pants", 1, "assigned")],
        )
        np.testing.assert_array_equal(
            entries[1]["mask"], mask_of((120, 190, 140, 200))
        )  # crop 1's own, score 0.6
        self.assertAlmostEqual(entries[1]["score"], 0.6, places=5)

    def test_an_unknown_garment_seen_in_two_crops_appears_once_the_more_confident(self):
        people = self.people(
            [(20, 10, 140, 190), (120, 10, 240, 190)],
            [(10, 190, 20, 100), (10, 190, 160, 240)],
        )
        # a bag in the gap between the two people, nobody's; crop 0 starts at x 8, crop 1 at x 108
        entries, _, _ = self.run_b(
            [[(BAG, 0.6, (100, 150, 97, 144))], [(BAG, 0.8, (100, 150, 0, 47))]],
            people,
            proximity=False,
        )
        (bag,) = entries
        self.assertEqual(
            (bag["class"], bag["status"], bag["person"]), ("bag", "unknown", None)
        )
        self.assertAlmostEqual(bag["score"], 0.8, places=5)
        np.testing.assert_array_equal(bag["mask"], mask_of((100, 150, 108, 155)))

    def test_unknown_garments_of_different_classes_or_low_overlap_stay(self):
        people = self.people(
            [(20, 10, 140, 190), (120, 10, 240, 190)],
            [(10, 190, 20, 100), (10, 190, 200, 240)],
        )
        entries, _, _ = self.run_b(
            [[(BAG, 0.6, (100, 150, 100, 130))], [(BAG, 0.8, (100, 150, 5, 15))]],
            people,
            proximity=False,
        )
        self.assertEqual(len(entries), 2)  # IoU 0: two distinct bags

    def test_a_mask_spanning_two_people_is_split_and_each_piece_kept_only_for_its_owner(
        self,
    ):
        people = self.people(
            [(20, 10, 120, 190), (70, 10, 170, 190)],
            [(10, 190, 20, 80), (10, 190, 80, 140)],
        )
        # crop 0 (x 10-130) sees one pants mask over both people; crop 1 (x 60-180) sees person 1's own pants
        entries, _, _ = self.run_b(
            [[(PANTS, 0.9, (120, 190, 40, 100))], [(PANTS, 0.7, (120, 190, 20, 80))]],
            people,
        )
        assigned = [
            (e["id"], e["person"]) for e in entries if e["status"] == "assigned"
        ]
        self.assertEqual(assigned, [("0-s0", 0), ("1", 1)])
        self.assertEqual(len(entries), 2)  # person 1's piece from crop 0 is dropped

    def test_dedupe_runs_per_person_as_in_the_whole_photo_pipeline(self):
        people = self.people([(20, 10, 120, 190)])
        entries, _, _ = self.run_b(
            [[(TOP, 0.9, (40, 100, 15, 85)), (TOP, 0.5, (45, 95, 20, 80))]], people
        )
        self.assertEqual(
            [(e["score"] > 0.7, e["status"]) for e in entries],
            [(True, "assigned"), (False, "duplicate")],
        )

    def test_no_person_falls_back_to_the_whole_photo_and_says_so(self):
        entries, notes, segmenter = self.run_b([[(TOP, 0.9, (40, 100, 25, 95))]], [])
        ((source, _),) = segmenter.calls
        self.assertEqual(source, str(self.photo))  # the whole photo, by path
        self.assertEqual(
            [(e["class"], e["status"]) for e in entries], [("top", "unknown")]
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("no person detected", notes[0])
        self.assertIn("whole-photo", notes[0])

    def test_a_tiny_person_is_skipped_and_noted(self):
        people = self.people(
            [(20, 10, 120, 190), (200, 100, 240, 190)]
        )  # second box is 40 px wide
        entries, notes, segmenter = self.run_b(
            [[(TOP, 0.9, (40, 100, 15, 85))]], people
        )
        self.assertEqual(len(segmenter.calls), 1)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(notes), 1)
        self.assertIn("person 1", notes[0])
        self.assertIn("under 64 px", notes[0])

    def test_when_every_crop_is_skipped_it_falls_back_to_the_whole_photo(self):
        people = self.people([(200, 100, 240, 190)])
        entries, notes, segmenter = self.run_b(
            [[(TOP, 0.9, (40, 100, 25, 95))]], people
        )
        self.assertEqual(segmenter.calls[0][0], str(self.photo))
        self.assertEqual(len(entries), 1)
        self.assertTrue(any("under 64 px" in n for n in notes))
        self.assertTrue(any("whole-photo" in n for n in notes))

    def test_a_person_at_the_photo_edge_gets_a_clamped_crop(self):
        people = self.people([(0, 10, 100, 190)])
        entries, _, segmenter = self.run_b([[(TOP, 0.9, (40, 100, 15, 85))]], people)
        self.assertEqual(
            (segmenter.calls[0][0].width, segmenter.calls[0][0].height), (110, 200)
        )
        np.testing.assert_array_equal(
            entries[0]["mask"], mask_of((40, 100, 15, 85))
        )  # the crop origin is x 0

    def test_more_than_eight_people_are_capped_at_the_eight_largest(self):
        shape = (100, 1100)
        boxes = [
            (100 * i + 10, 5, 100 * i + 80, 5 + 70 + 2 * i) for i in range(10)
        ]  # taller with i, 70 px wide
        model = FakePersonModel(
            [(*b, 0.9) for b in boxes],
            shape,
            rect_masks(shape, [(b[1], b[3], b[0], b[2]) for b in boxes]),
        )
        people = person_masks(model, self.photo)
        Image.new("RGB", (shape[1], shape[0])).save(self.photo)
        segmenter = CropSegmenter([[] for _ in range(8)], shape)
        entries, notes = person_first.segment_photo(
            "person_first", segmenter, self.photo, people
        )
        self.assertEqual(len(segmenter.calls), 8)
        self.assertEqual(
            [c[0].width for c in segmenter.calls], [84] * 8
        )  # people 2..9, the largest boxes
        self.assertEqual(entries, [])
        self.assertEqual(len(notes), 1)
        self.assertIn("10 people", notes[0])
        self.assertIn("8 largest", notes[0])

    def test_the_crops_come_from_the_upright_photo(self):
        # stored 300 wide x 200 tall with EXIF orientation 6: upright it is 200 wide x 300 tall, like the detectors see it
        exif = Image.Exif()
        exif[0x0112] = 6
        Image.new("RGB", (300, 200), (128, 128, 128)).save(self.photo, exif=exif)
        shape = (300, 200)
        model = FakePersonModel(
            [(20, 10, 120, 290, 0.9)], shape, rect_masks(shape, [(10, 290, 20, 120)])
        )
        people = person_masks(model, self.photo)
        segmenter = CropSegmenter([[]], shape)
        person_first.segment_photo("person_first", segmenter, self.photo, people)
        self.assertEqual(
            (segmenter.calls[0][0].width, segmenter.calls[0][0].height), (120, 300)
        )

    def test_unknown_strategy(self):
        with self.assertRaises(ValueError):
            person_first.segment_photo(
                "sideways", CropSegmenter([], SHAPE), self.photo, []
            )

    def test_whole_strategy_is_the_existing_pipeline(self):
        people = self.people([(20, 10, 120, 190), (180, 20, 280, 190)])
        segmenter = CropSegmenter(
            [
                [
                    (TOP, 0.9, (40, 100, 25, 95)),
                    (TOP, 0.5, (45, 95, 30, 90)),
                    (PANTS, 0.7, (120, 180, 200, 260)),
                ]
            ],
            SHAPE,
        )
        entries, notes = person_first.segment_photo(
            "whole", segmenter, self.photo, people, id_prefix="s-"
        )
        self.assertEqual(notes, [])
        self.assertEqual(len(segmenter.calls), 1)
        self.assertEqual(segmenter.calls[0][0], str(self.photo))
        self.assertEqual(
            [(e["id"], e["status"], e["person"]) for e in entries],
            [("s-0", "assigned", 0), ("s-1", "assigned", 1), ("s-2", "duplicate", 0)],
        )
        queries = segmenter_queries(
            CropSegmenter([[(TOP, 0.9, (40, 100, 25, 95))]], SHAPE), [self.photo]
        )
        self.assertEqual(queries[0]["photo"], str(self.photo))


if __name__ == "__main__":
    unittest.main()
