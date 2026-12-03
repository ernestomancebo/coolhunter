"""Garment-to-person association by box overlap and body region: pure functions on synthetic masks."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/outfit_assembly"))
import associate

H, W = 100, 100


def mask(top, bottom, left, right):
    out = np.zeros((H, W), dtype=bool)
    out[top:bottom, left:right] = True
    return out


def garment(cls, m, score=0.9):
    return {"class": cls, "mask": m, "score": score}


def person(x1, y1, x2, y2, conf=0.9):
    return {"box": [x1, y1, x2, y2], "conf": conf}


class ShareTest(unittest.TestCase):
    def test_inside_partial_outside_and_empty(self):
        m = mask(10, 20, 10, 30)
        self.assertEqual(associate.share(m, [0, 0, 100, 100]), 1.0)
        self.assertEqual(associate.share(m, [0, 0, 20, 100]), 0.5)
        self.assertEqual(associate.share(m, [50, 50, 90, 90]), 0.0)
        self.assertEqual(associate.share(np.zeros((H, W), dtype=bool), [0, 0, 100, 100]), 0.0)


class AssociateTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((associate.MIN_SHARE, associate.MARGIN), (0.6, 0.15))
        self.assertEqual(associate.REGIONS["footwear"], (0.75, 1.05))
        self.assertEqual(associate.REGIONS["headwear"], (-0.10, 0.25))
        self.assertEqual(len(associate.REGIONS), 12)

    def test_single_clear_person(self):
        out = associate.associate([garment("top", mask(30, 50, 30, 70))], [person(20, 0, 80, 100)])
        self.assertEqual(out[0]["person"], 0)
        self.assertEqual(out[0]["status"], "assigned")
        self.assertEqual(out[0]["share"], 1.0)

    def test_two_side_by_side_people(self):
        people = [person(0, 0, 50, 100), person(50, 0, 100, 100)]
        garments = [garment("top", mask(30, 50, 5, 45)), garment("top", mask(30, 50, 55, 95)),
                    garment("pants", mask(60, 90, 60, 90))]
        out = associate.associate(garments, people)
        self.assertEqual([r["person"] for r in out], [0, 1, 1])
        self.assertTrue(all(r["status"] == "assigned" for r in out))

    def test_overlapping_boxes_region_decides(self):
        # the pants centroid sits at height 0.7 of the tall person but 0.25 of the short one: only the tall one fits
        people = [person(0, 0, 100, 100), person(0, 40, 100, 140)]
        out = associate.associate([garment("pants", mask(60, 80, 20, 80))], people)
        self.assertEqual((out[0]["person"], out[0]["status"]), (0, "assigned"))

    def test_garment_in_nobodys_box(self):
        out = associate.associate([garment("top", mask(30, 50, 0, 20))], [person(50, 0, 100, 100)])
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["share"]), (None, "unknown", 0.0))
        self.assertEqual(out[0]["reason"], "no person contains it")

    def test_margin_tie_is_too_close_to_call(self):
        people = [person(0, 0, 60, 100), person(40, 0, 100, 100)]
        out = associate.associate([garment("top", mask(30, 50, 40, 60))], people)
        self.assertEqual((out[0]["person"], out[0]["status"]), (None, "unknown"))
        self.assertEqual(out[0]["reason"], "too close to call")

    def test_footwear_at_bottom_and_top_of_box(self):
        people = [person(0, 0, 100, 100)]
        low, high = associate.associate(
            [garment("footwear", mask(88, 98, 20, 60)), garment("footwear", mask(2, 12, 20, 60))], people
        )
        self.assertEqual(low["status"], "assigned")
        self.assertEqual((high["status"], high["reason"]), ("unknown", "implausible region"))

    def test_empty_mask(self):
        out = associate.associate([garment("top", np.zeros((H, W), dtype=bool))], [person(0, 0, 100, 100)])
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["reason"]), (None, "unknown", "empty mask"))

    def test_no_people_everything_unknown(self):
        out = associate.associate([garment("top", mask(30, 50, 30, 70)), garment("bag", mask(1, 5, 1, 5))], [])
        self.assertEqual([r["status"] for r in out], ["unknown", "unknown"])
        self.assertEqual([r["person"] for r in out], [None, None])
        self.assertEqual(associate.associate([], []), [])

    def test_min_share_boundary(self):
        # 6 of 10 columns inside the box: share exactly 0.6 is accepted, 5 of 10 is not
        m = mask(30, 50, 40, 50)
        at = associate.associate([garment("top", mask(30, 50, 44, 54))], [person(0, 0, 50, 100)])
        self.assertEqual((at[0]["share"], at[0]["status"]), (0.6, "assigned"))
        below = associate.associate([garment("top", mask(30, 50, 45, 55))], [person(0, 0, 50, 100)])
        self.assertEqual((below[0]["share"], below[0]["status"]), (0.5, "unknown"))
        self.assertEqual(below[0]["reason"], "no person contains it")
        self.assertEqual(associate.share(m, [0, 0, 50, 100]), 1.0)

    def test_margin_boundary(self):
        # first box holds the whole mask; the second holds 85% (gap 0.15, accepted) or 86% (gap 0.14, too close)
        m = mask(30, 50, 0, 100)
        out = associate.associate([garment("top", m)], [person(0, 0, 100, 100), person(0, 0, 85, 100)])
        self.assertEqual((out[0]["person"], out[0]["status"]), (0, "assigned"))
        out = associate.associate([garment("top", m)], [person(0, 0, 100, 100), person(0, 0, 86, 100)])
        self.assertEqual((out[0]["status"], out[0]["reason"]), ("unknown", "too close to call"))

    def test_region_boundaries_are_inclusive(self):
        # top allows 0.10..0.65 of a 0..100 box: a mask centred at 10.0 is in, at 9.5 is out
        people = [person(0, 0, 100, 100)]
        edge = associate.associate([garment("top", mask(5, 15, 0, 100))], people)  # centroid 10.0
        self.assertEqual(edge[0]["status"], "assigned")
        out = associate.associate([garment("top", mask(4, 15, 0, 100))], people)  # centroid 9.5
        self.assertEqual(out[0]["reason"], "implausible region")


class DedupeTest(unittest.TestCase):
    def test_duplicate_tops_keep_the_highest_score(self):
        people = [person(0, 0, 100, 100)]
        garments = [garment("top", mask(20, 40, 10, 90), 0.5), garment("top", mask(25, 45, 10, 90), 0.8),
                    garment("pants", mask(60, 90, 10, 90), 0.4)]
        results = associate.associate(garments, people)
        out = associate.dedupe(garments, results)
        self.assertEqual([r["status"] for r in out], ["duplicate", "assigned", "assigned"])
        self.assertEqual(out[0]["person"], 0)

    def test_same_class_on_different_people_is_kept(self):
        people = [person(0, 0, 50, 100), person(50, 0, 100, 100)]
        garments = [garment("top", mask(30, 50, 5, 45)), garment("top", mask(30, 50, 55, 95))]
        out = associate.dedupe(garments, associate.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["assigned", "assigned"])

    def test_unknown_stays_unknown_and_input_not_mutated(self):
        garments = [garment("top", mask(30, 50, 0, 20))]
        results = associate.associate(garments, [person(50, 0, 100, 100)])
        out = associate.dedupe(garments, results)
        self.assertEqual(out[0]["status"], "unknown")
        self.assertIsNot(out[0], results[0])


class RegionGroupTest(unittest.TestCase):
    def test_every_class_has_a_group(self):
        self.assertEqual(set(associate.REGION_GROUP), set(associate.REGIONS))
        self.assertEqual(set(associate.REGION_GROUP.values()), {"head", "upper", "lower", "full", "feet", "accessory"})


if __name__ == "__main__":
    unittest.main()
