"""Garment-to-person association by person instance masks and body region: pure functions on synthetic masks."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/outfit_assembly"))
import associate

H, W = 100, 100


def mask(top, bottom, left, right, shape=(H, W)):
    out = np.zeros(shape, dtype=bool)
    out[top:bottom, left:right] = True
    return out


def garment(cls, m, score=0.9, gid=None):
    out = {"class": cls, "mask": m, "score": score}
    if gid is not None:
        out["id"] = gid
    return out


def person(m, box=None, conf=0.9):
    """A person from a boolean mask; the box defaults to the mask's bounding box."""
    if box is None:
        rows, cols = np.nonzero(m)
        box = [int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1]
    return {"box": box, "conf": conf, "mask": m}


def two_people():
    """Left person columns 0-60, right person columns 40-100: columns 40-60 are contested."""
    return [person(mask(0, 100, 0, 60)), person(mask(0, 100, 40, 100))]


class ConstantsTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((associate.MIN_SHARE, associate.MARGIN), (0.6, 0.15))
        self.assertEqual((associate.SPLIT_SHARE, associate.MIN_PIECE_AREA), (0.25, 400))
        self.assertEqual(associate.PAIRED, {"footwear"})
        self.assertEqual(associate.REGIONS["footwear"], (0.75, 1.05))
        self.assertEqual(len(associate.REGIONS), 12)

    def test_the_box_only_rule_is_gone(self):
        self.assertFalse(hasattr(associate, "share"))


class OwnershipTest(unittest.TestCase):
    def test_owned_contested_and_unowned_pixels(self):
        owner = associate.ownership(two_people(), (H, W))
        self.assertEqual(owner[50, 10], 0)
        self.assertEqual(owner[50, 90], 1)
        self.assertEqual(owner[50, 50], associate.CONTESTED)
        self.assertEqual(associate.ownership([person(mask(0, 50, 0, 50))], (H, W))[80, 80], associate.UNOWNED)

    def test_no_people(self):
        self.assertTrue((associate.ownership([], (H, W)) == associate.UNOWNED).all())


class NoSplitTest(unittest.TestCase):
    def test_single_clear_person(self):
        out = associate.associate([garment("top", mask(30, 50, 30, 50))], [person(mask(0, 100, 20, 80))])
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["share"]), (0, "assigned", 1.0))
        self.assertIsNone(out[0]["split_from"])
        self.assertEqual(out[0]["id"], "0")

    def test_two_people_each_own_their_garment(self):
        garments = [garment("top", mask(30, 50, 5, 35)), garment("top", mask(30, 50, 65, 95)),
                    garment("pants", mask(60, 90, 70, 90))]
        out = associate.associate(garments, two_people())
        self.assertEqual([r["person"] for r in out], [0, 1, 1])
        self.assertTrue(all(r["status"] == "assigned" for r in out))

    def test_contested_pixels_belong_to_nobody(self):
        # a garment only in the overlap of the two people is owned by nobody
        out = associate.associate([garment("top", mask(30, 50, 42, 58))], two_people())
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["reason"]), (None, "unknown", "no person owns it"))
        self.assertEqual(out[0]["share"], 0.0)

    def test_garment_outside_every_person(self):
        out = associate.associate([garment("top", mask(30, 50, 0, 20))], [person(mask(0, 100, 50, 100))])
        self.assertEqual((out[0]["status"], out[0]["reason"]), ("unknown", "no person owns it"))

    def test_region_decides_between_two_owners(self):
        # half of a small pants mask (200 px each, too small to split) is owned by each person; the pants centroid is at
        # height 0.7 of the first person's box but 0.25 of the second's, so only the first is a candidate
        shape = (140, 100)
        people = [person(mask(0, 140, 0, 50, shape), box=[0, 0, 50, 100]),
                  person(mask(0, 140, 50, 100, shape), box=[50, 40, 100, 140])]
        out = associate.associate([garment("pants", mask(60, 80, 40, 60, shape))], people, min_share=0.4)
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["share"]), (0, "assigned", 0.5))
        out = associate.associate([garment("pants", mask(60, 80, 40, 60, shape))], people)
        self.assertEqual((out[0]["status"], out[0]["reason"]), ("unknown", "no person owns it"))

    def test_implausible_region(self):
        out = associate.associate([garment("footwear", mask(2, 12, 20, 60))], [person(mask(0, 100, 0, 100))])
        self.assertEqual((out[0]["status"], out[0]["reason"]), ("unknown", "implausible region"))
        low = associate.associate([garment("footwear", mask(88, 98, 20, 60))], [person(mask(0, 100, 0, 100))])
        self.assertEqual(low[0]["status"], "assigned")

    def test_region_boundaries_are_inclusive(self):
        people = [person(mask(0, 100, 0, 100))]
        edge = associate.associate([garment("top", mask(5, 15, 0, 100))], people)  # centroid 10.0, top allows 0.10
        self.assertEqual(edge[0]["status"], "assigned")
        out = associate.associate([garment("top", mask(4, 15, 0, 100))], people)  # centroid 9.5
        self.assertEqual(out[0]["reason"], "implausible region")

    def test_empty_mask(self):
        out = associate.associate([garment("top", np.zeros((H, W), dtype=bool))], [person(mask(0, 100, 0, 100))])
        self.assertEqual((out[0]["person"], out[0]["status"], out[0]["reason"]), (None, "unknown", "empty mask"))

    def test_no_people_everything_unknown(self):
        out = associate.associate([garment("top", mask(30, 50, 30, 70)), garment("bag", mask(1, 5, 1, 5))], [])
        self.assertEqual([r["status"] for r in out], ["unknown", "unknown"])
        self.assertEqual(associate.associate([], []), [])

    def test_min_share_boundary(self):
        # 12 of 20 columns owned by the person (the other 8 unowned): share exactly 0.6 is accepted
        people = [person(mask(0, 100, 0, 52))]
        at = associate.associate([garment("top", mask(30, 50, 40, 60))], people)
        self.assertEqual((at[0]["share"], at[0]["status"]), (0.6, "assigned"))
        below = associate.associate([garment("top", mask(30, 50, 41, 61))], people)
        self.assertAlmostEqual(below[0]["share"], 0.55)
        self.assertEqual((below[0]["status"], below[0]["reason"]), ("unknown", "no person owns it"))

    def test_margin_makes_two_close_candidates_too_close_to_call(self):
        # two disjoint people whose shares differ by less than the margin
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        out = associate.associate([garment("top", mask(30, 50, 0, 100))], people, min_share=0.3, split_share=0.9)
        self.assertEqual((out[0]["status"], out[0]["reason"]), ("unknown", "too close to call"))
        out = associate.associate([garment("top", mask(30, 50, 0, 100))], people, min_share=0.3, split_share=0.9,
                                  margin=0.0)
        self.assertEqual(out[0]["status"], "assigned")


class SplitTest(unittest.TestCase):
    def setup_people(self):
        # side by side, touching: person 0 columns 0-50, person 1 columns 50-100
        return [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]

    def test_piece_ids_do_not_reveal_the_person_index(self):
        # same picture, people listed in the opposite order: ids still count the pieces left to right
        swapped = list(reversed(self.setup_people()))
        garments = [garment("pants", mask(55, 95, 20, 80), score=0.8, gid="7-3")]
        out = associate.associate(garments, swapped)
        self.assertEqual([e["id"] for e in out], ["7-3-s0", "7-3-s1"])
        self.assertEqual([e["person"] for e in out], [1, 0])

    def test_one_mask_spanning_two_people_is_split(self):
        garments = [garment("pants", mask(55, 95, 20, 80), score=0.8, gid="7-3")]
        out = associate.associate(garments, self.setup_people())
        self.assertEqual([e["id"] for e in out], ["7-3-s0", "7-3-s1"])
        self.assertEqual([e["split_from"] for e in out], ["7-3", "7-3"])
        self.assertEqual([e["person"] for e in out], [0, 1])
        self.assertEqual([e["status"] for e in out], ["assigned", "assigned"])
        self.assertEqual([e["class"] for e in out], ["pants", "pants"])
        self.assertEqual([e["score"] for e in out], [0.8, 0.8])
        np.testing.assert_array_equal(out[0]["mask"], mask(55, 95, 20, 50))
        np.testing.assert_array_equal(out[1]["mask"], mask(55, 95, 50, 80))
        self.assertEqual(out[0]["share"], 0.5)

    def test_contested_pixels_are_in_no_piece(self):
        people = [person(mask(0, 100, 0, 55)), person(mask(0, 100, 45, 100))]
        out = associate.associate([garment("pants", mask(55, 95, 20, 80))], people)
        self.assertEqual(len(out), 2)
        np.testing.assert_array_equal(out[0]["mask"], mask(55, 95, 20, 45))
        np.testing.assert_array_equal(out[1]["mask"], mask(55, 95, 55, 80))

    def test_piece_below_min_area_prevents_the_split(self):
        # person 1 owns 30% of the garment but only 6 x 20 = 120 pixels: no split, the rule falls back to shares
        people = [person(mask(0, 100, 0, 70)), person(mask(0, 100, 70, 100))]
        out = associate.associate([garment("pants", mask(60, 80, 50, 80))], people)
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0]["split_from"])

    def test_split_share_boundary(self):
        # person 1 owns exactly 25% (25 of 100 columns): split; 24% of the columns: no split
        people = [person(mask(0, 100, 0, 75)), person(mask(0, 100, 75, 100))]
        out = associate.associate([garment("pants", mask(55, 95, 0, 100))], people, min_piece_area=1)
        self.assertEqual(len(out), 2)
        out = associate.associate([garment("pants", mask(55, 95, 0, 100))],
                                  [people[0], person(mask(0, 100, 76, 100))], min_piece_area=1)
        self.assertEqual(len(out), 1)

    def test_min_piece_area_boundary(self):
        # two pieces of exactly 20 x 20 = 400 pixels each: split; one pixel fewer in a piece: no split
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        out = associate.associate([garment("pants", mask(60, 80, 30, 70))], people)
        self.assertEqual(len(out), 2)
        out = associate.associate([garment("pants", mask(60, 80, 31, 70))], people)
        self.assertEqual(len(out), 1)

    def test_piece_with_implausible_region_is_unknown(self):
        # the right person's box ends at 50, so the pants piece sits below it (height > 0.95)
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100), box=[50, 0, 100, 50])]
        out = associate.associate([garment("pants", mask(55, 95, 20, 80))], people)
        self.assertEqual((out[0]["status"], out[1]["status"]), ("assigned", "unknown"))
        self.assertEqual(out[1]["reason"], "implausible region")
        self.assertIsNone(out[1]["person"])
        self.assertEqual(out[1]["split_from"], "0")

    def test_default_ids_are_the_indexes(self):
        out = associate.associate([garment("top", mask(30, 50, 5, 20)), garment("pants", mask(55, 95, 20, 80))],
                                  self.setup_people())
        self.assertEqual([e["id"] for e in out], ["0", "1-s0", "1-s1"])


class DedupeTest(unittest.TestCase):
    def test_duplicate_tops_keep_the_highest_score(self):
        people = [person(mask(0, 100, 0, 100))]
        garments = [garment("top", mask(20, 40, 10, 90), 0.5), garment("top", mask(25, 45, 10, 90), 0.8),
                    garment("pants", mask(60, 90, 10, 90), 0.4)]
        out = associate.dedupe(associate.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["duplicate", "assigned", "assigned"])
        self.assertEqual(out[0]["person"], 0)

    def test_paired_classes_are_not_duplicates(self):
        people = [person(mask(0, 100, 0, 100))]
        garments = [garment("footwear", mask(88, 98, 20, 40), 0.5), garment("footwear", mask(88, 98, 60, 80), 0.8)]
        out = associate.dedupe(associate.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["assigned", "assigned"])

    def test_same_class_on_different_people_is_kept(self):
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        garments = [garment("top", mask(30, 50, 5, 45)), garment("top", mask(30, 50, 55, 95))]
        out = associate.dedupe(associate.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["assigned", "assigned"])

    def test_unknown_stays_unknown_and_input_not_mutated(self):
        results = associate.associate([garment("top", mask(30, 50, 0, 20))], [person(mask(0, 100, 50, 100))])
        out = associate.dedupe(results)
        self.assertEqual(out[0]["status"], "unknown")
        self.assertIsNot(out[0], results[0])


class RegionGroupTest(unittest.TestCase):
    def test_every_class_has_a_group(self):
        self.assertEqual(set(associate.REGION_GROUP), set(associate.REGIONS))
        self.assertEqual(set(associate.REGION_GROUP.values()), {"head", "upper", "lower", "full", "feet", "accessory"})


if __name__ == "__main__":
    unittest.main()
