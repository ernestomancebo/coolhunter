"""Garment-to-person association by person instance masks and body region: pure functions on synthetic masks."""

import unittest

import numpy as np
from coolhunter_core import association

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
        box = [
            int(cols.min()),
            int(rows.min()),
            int(cols.max()) + 1,
            int(rows.max()) + 1,
        ]
    return {"box": box, "conf": conf, "mask": m}


def two_people():
    """Left person columns 0-60, right person columns 40-100: columns 40-60 are contested."""
    return [person(mask(0, 100, 0, 60)), person(mask(0, 100, 40, 100))]


class ConstantsTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((association.MIN_SHARE, association.MARGIN), (0.6, 0.15))
        self.assertEqual(
            (association.SPLIT_SHARE, association.MIN_PIECE_AREA), (0.25, 400)
        )
        self.assertEqual(association.PAIRED, {"footwear"})
        self.assertEqual(association.REGIONS["footwear"], (0.75, 1.05))
        self.assertEqual(len(association.REGIONS), 12)

    def test_the_box_only_rule_is_gone(self):
        self.assertFalse(hasattr(association, "share"))


class OwnershipTest(unittest.TestCase):
    def test_owned_contested_and_unowned_pixels(self):
        owner = association.ownership(two_people(), (H, W))
        self.assertEqual(owner[50, 10], 0)
        self.assertEqual(owner[50, 90], 1)
        self.assertEqual(owner[50, 50], association.CONTESTED)
        self.assertEqual(
            association.ownership([person(mask(0, 50, 0, 50))], (H, W))[80, 80],
            association.UNOWNED,
        )

    def test_no_people(self):
        self.assertTrue(
            (association.ownership([], (H, W)) == association.UNOWNED).all()
        )


class NoSplitTest(unittest.TestCase):
    def test_single_clear_person(self):
        out = association.associate(
            [garment("top", mask(30, 50, 30, 50))], [person(mask(0, 100, 20, 80))]
        )
        self.assertEqual(
            (out[0]["person"], out[0]["status"], out[0]["share"]), (0, "assigned", 1.0)
        )
        self.assertIsNone(out[0]["split_from"])
        self.assertEqual(out[0]["id"], "0")

    def test_two_people_each_own_their_garment(self):
        garments = [
            garment("top", mask(30, 50, 5, 35)),
            garment("top", mask(30, 50, 65, 95)),
            garment("pants", mask(60, 90, 70, 90)),
        ]
        out = association.associate(garments, two_people())
        self.assertEqual([r["person"] for r in out], [0, 1, 1])
        self.assertTrue(all(r["status"] == "assigned" for r in out))

    def test_contested_pixels_belong_to_nobody(self):
        # a garment only in the overlap of the two people is owned by nobody
        out = association.associate(
            [garment("top", mask(30, 50, 42, 58))], two_people()
        )
        self.assertEqual(
            (out[0]["person"], out[0]["status"], out[0]["reason"]),
            (None, "unknown", "no person owns it"),
        )
        self.assertEqual(out[0]["share"], 0.0)

    def test_garment_outside_every_person(self):
        out = association.associate(
            [garment("top", mask(30, 50, 0, 20))], [person(mask(0, 100, 50, 100))]
        )
        self.assertEqual(
            (out[0]["status"], out[0]["reason"]), ("unknown", "no person owns it")
        )

    def test_region_decides_between_two_owners(self):
        # half of a small pants mask (200 px each, too small to split) is owned by each person; the pants centroid is at
        # height 0.7 of the first person's box but 0.25 of the second's, so only the first is a candidate
        shape = (140, 100)
        people = [
            person(mask(0, 140, 0, 50, shape), box=[0, 0, 50, 100]),
            person(mask(0, 140, 50, 100, shape), box=[50, 40, 100, 140]),
        ]
        out = association.associate(
            [garment("pants", mask(60, 80, 40, 60, shape))], people, min_share=0.4
        )
        self.assertEqual(
            (out[0]["person"], out[0]["status"], out[0]["share"]), (0, "assigned", 0.5)
        )
        out = association.associate(
            [garment("pants", mask(60, 80, 40, 60, shape))], people
        )
        self.assertEqual(
            (out[0]["status"], out[0]["reason"]), ("unknown", "no person owns it")
        )

    def test_implausible_region(self):
        out = association.associate(
            [garment("footwear", mask(2, 12, 20, 60))], [person(mask(0, 100, 0, 100))]
        )
        self.assertEqual(
            (out[0]["status"], out[0]["reason"]), ("unknown", "implausible region")
        )
        low = association.associate(
            [garment("footwear", mask(88, 98, 20, 60))], [person(mask(0, 100, 0, 100))]
        )
        self.assertEqual(low[0]["status"], "assigned")

    def test_region_boundaries_are_inclusive(self):
        people = [person(mask(0, 100, 0, 100))]
        edge = association.associate(
            [garment("top", mask(5, 15, 0, 100))], people
        )  # centroid 10.0, top allows 0.10
        self.assertEqual(edge[0]["status"], "assigned")
        out = association.associate(
            [garment("top", mask(4, 15, 0, 100))], people
        )  # centroid 9.5
        self.assertEqual(out[0]["reason"], "implausible region")

    def test_empty_mask(self):
        out = association.associate(
            [garment("top", np.zeros((H, W), dtype=bool))],
            [person(mask(0, 100, 0, 100))],
        )
        self.assertEqual(
            (out[0]["person"], out[0]["status"], out[0]["reason"]),
            (None, "unknown", "empty mask"),
        )

    def test_no_people_everything_unknown(self):
        out = association.associate(
            [garment("top", mask(30, 50, 30, 70)), garment("bag", mask(1, 5, 1, 5))], []
        )
        self.assertEqual([r["status"] for r in out], ["unknown", "unknown"])
        self.assertEqual(association.associate([], []), [])

    def test_min_share_boundary(self):
        # 12 of 20 columns owned by the person (the other 8 unowned): share exactly 0.6 is accepted
        people = [person(mask(0, 100, 0, 52))]
        at = association.associate([garment("top", mask(30, 50, 40, 60))], people)
        self.assertEqual((at[0]["share"], at[0]["status"]), (0.6, "assigned"))
        below = association.associate([garment("top", mask(30, 50, 41, 61))], people)
        self.assertAlmostEqual(below[0]["share"], 0.55)
        self.assertEqual(
            (below[0]["status"], below[0]["reason"]), ("unknown", "no person owns it")
        )

    def test_margin_makes_two_close_candidates_too_close_to_call(self):
        # two disjoint people whose shares differ by less than the margin
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        out = association.associate(
            [garment("top", mask(30, 50, 0, 100))],
            people,
            min_share=0.3,
            split_share=0.9,
        )
        self.assertEqual(
            (out[0]["status"], out[0]["reason"]), ("unknown", "too close to call")
        )
        out = association.associate(
            [garment("top", mask(30, 50, 0, 100))],
            people,
            min_share=0.3,
            split_share=0.9,
            margin=0.0,
        )
        self.assertEqual(out[0]["status"], "assigned")


class SplitTest(unittest.TestCase):
    def setup_people(self):
        # side by side, touching: person 0 columns 0-50, person 1 columns 50-100
        return [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]

    def test_piece_ids_do_not_reveal_the_person_index(self):
        # same picture, people listed in the opposite order: ids still count the pieces left to right
        swapped = list(reversed(self.setup_people()))
        garments = [garment("pants", mask(55, 95, 20, 80), score=0.8, gid="7-3")]
        out = association.associate(garments, swapped)
        self.assertEqual([e["id"] for e in out], ["7-3-s0", "7-3-s1"])
        self.assertEqual([e["person"] for e in out], [1, 0])

    def test_one_mask_spanning_two_people_is_split(self):
        garments = [garment("pants", mask(55, 95, 20, 80), score=0.8, gid="7-3")]
        out = association.associate(garments, self.setup_people())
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
        out = association.associate([garment("pants", mask(55, 95, 20, 80))], people)
        self.assertEqual(len(out), 2)
        np.testing.assert_array_equal(out[0]["mask"], mask(55, 95, 20, 45))
        np.testing.assert_array_equal(out[1]["mask"], mask(55, 95, 55, 80))

    def test_piece_below_min_area_prevents_the_split(self):
        # person 1 owns 30% of the garment but only 6 x 20 = 120 pixels: no split, the rule falls back to shares
        people = [person(mask(0, 100, 0, 70)), person(mask(0, 100, 70, 100))]
        out = association.associate([garment("pants", mask(60, 80, 50, 80))], people)
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0]["split_from"])

    def test_split_share_boundary(self):
        # person 1 owns exactly 25% (25 of 100 columns): split; 24% of the columns: no split
        people = [person(mask(0, 100, 0, 75)), person(mask(0, 100, 75, 100))]
        out = association.associate(
            [garment("pants", mask(55, 95, 0, 100))], people, min_piece_area=1
        )
        self.assertEqual(len(out), 2)
        out = association.associate(
            [garment("pants", mask(55, 95, 0, 100))],
            [people[0], person(mask(0, 100, 76, 100))],
            min_piece_area=1,
        )
        self.assertEqual(len(out), 1)

    def test_min_piece_area_boundary(self):
        # two pieces of exactly 20 x 20 = 400 pixels each: split; one pixel fewer in a piece: no split
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        out = association.associate([garment("pants", mask(60, 80, 30, 70))], people)
        self.assertEqual(len(out), 2)
        out = association.associate([garment("pants", mask(60, 80, 31, 70))], people)
        self.assertEqual(len(out), 1)

    def test_piece_with_implausible_region_is_unknown(self):
        # the right person's box ends at 50, so the pants piece sits below it (height > 0.95)
        people = [
            person(mask(0, 100, 0, 50)),
            person(mask(0, 100, 50, 100), box=[50, 0, 100, 50]),
        ]
        out = association.associate([garment("pants", mask(55, 95, 20, 80))], people)
        self.assertEqual((out[0]["status"], out[1]["status"]), ("assigned", "unknown"))
        self.assertEqual(out[1]["reason"], "implausible region")
        self.assertIsNone(out[1]["person"])
        self.assertEqual(out[1]["split_from"], "0")

    def test_default_ids_are_the_indexes(self):
        out = association.associate(
            [
                garment("top", mask(30, 50, 5, 20)),
                garment("pants", mask(55, 95, 20, 80)),
            ],
            self.setup_people(),
        )
        self.assertEqual([e["id"] for e in out], ["0", "1-s0", "1-s1"])


class DedupeTest(unittest.TestCase):
    def test_duplicate_tops_keep_the_highest_score(self):
        people = [person(mask(0, 100, 0, 100))]
        garments = [
            garment("top", mask(20, 40, 10, 90), 0.5),
            garment("top", mask(25, 45, 10, 90), 0.8),
            garment("pants", mask(60, 90, 10, 90), 0.4),
        ]
        out = association.dedupe(association.associate(garments, people))
        self.assertEqual(
            [r["status"] for r in out], ["duplicate", "assigned", "assigned"]
        )
        self.assertEqual(out[0]["person"], 0)

    def test_paired_classes_are_not_duplicates(self):
        people = [person(mask(0, 100, 0, 100))]
        garments = [
            garment("footwear", mask(88, 98, 20, 40), 0.5),
            garment("footwear", mask(88, 98, 60, 80), 0.8),
        ]
        out = association.dedupe(association.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["assigned", "assigned"])

    def test_same_class_on_different_people_is_kept(self):
        people = [person(mask(0, 100, 0, 50)), person(mask(0, 100, 50, 100))]
        garments = [
            garment("top", mask(30, 50, 5, 45)),
            garment("top", mask(30, 50, 55, 95)),
        ]
        out = association.dedupe(association.associate(garments, people))
        self.assertEqual([r["status"] for r in out], ["assigned", "assigned"])

    def test_unknown_stays_unknown_and_input_not_mutated(self):
        results = association.associate(
            [garment("top", mask(30, 50, 0, 20))], [person(mask(0, 100, 50, 100))]
        )
        out = association.dedupe(results)
        self.assertEqual(out[0]["status"], "unknown")
        self.assertIsNot(out[0], results[0])


def entry(gid, cls, m, score, person_=0, status="assigned"):
    return {
        "id": gid,
        "split_from": None,
        "class": cls,
        "mask": m,
        "score": score,
        "person": person_,
        "status": status,
        "share": 1.0,
        "reason": "owned",
    }


def statuses(out):
    return {e["id"]: e["status"] for e in out}


class DedupeRulesTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((association.DUP_IOU, association.NEST_SHARE), (0.5, 0.5))

    def test_near_identical_pair_keeps_the_higher_score(self):
        out = association.dedupe(
            [
                entry("a", "top", mask(20, 60, 10, 90), 0.6),
                entry("b", "top", mask(21, 60, 10, 90), 0.9),
            ]
        )
        self.assertEqual(statuses(out), {"a": "duplicate", "b": "assigned"})
        self.assertIn("b", out[0]["reason"])
        self.assertIn("duplicate", out[0]["reason"])

    def test_nested_pair_keeps_the_larger_even_when_lower_scoring(self):
        sliver, coat = (
            mask(20, 40, 10, 30),
            mask(10, 70, 10, 50),
        )  # inside the coat, IoU 400/2400
        out = association.dedupe(
            [entry("sliver", "outer", sliver, 0.9), entry("coat", "outer", coat, 0.6)]
        )
        self.assertEqual(statuses(out), {"sliver": "duplicate", "coat": "assigned"})
        self.assertIn("nested", out[0]["reason"])
        self.assertIn("coat", out[0]["reason"])

    def test_nested_pair_where_the_higher_scoring_is_larger_drops_the_small_one(self):
        out = association.dedupe(
            [
                entry("coat", "outer", mask(10, 70, 10, 50), 0.9),
                entry("sliver", "outer", mask(20, 40, 10, 30), 0.6),
            ]
        )
        self.assertEqual(statuses(out), {"coat": "assigned", "sliver": "duplicate"})
        self.assertIn("nested", out[1]["reason"])

    def test_disjoint_pair_keeps_both(self):
        out = association.dedupe(
            [
                entry("a", "outer", mask(10, 70, 10, 50), 0.9),
                entry("b", "outer", mask(80, 90, 60, 70), 0.5),
            ]
        )
        self.assertEqual(statuses(out), {"a": "assigned", "b": "assigned"})
        self.assertEqual(out[1]["reason"], "owned")

    def test_three_instances_mix_the_rules(self):
        big = mask(0, 40, 0, 40)  # 1600
        out = association.dedupe(
            [
                entry("big", "top", big, 0.9),
                entry(
                    "twin", "top", mask(0, 40, 0, 39), 0.8
                ),  # IoU high with big: duplicate
                entry("far", "top", mask(60, 80, 60, 80), 0.7),  # disjoint: distinct
            ]
        )
        self.assertEqual(
            statuses(out), {"big": "assigned", "twin": "duplicate", "far": "assigned"}
        )
        # a lower-scoring larger one replaces the kept small one but a distinct one survives
        out = association.dedupe(
            [
                entry("small", "top", mask(10, 20, 10, 20), 0.9),
                entry("far", "top", mask(60, 80, 60, 80), 0.8),
                entry("large", "top", mask(0, 40, 0, 40), 0.5),
            ]
        )
        self.assertEqual(
            statuses(out),
            {"small": "duplicate", "far": "assigned", "large": "assigned"},
        )

    def test_candidate_replaces_every_kept_instance_nested_in_it(self):
        out = association.dedupe(
            [
                entry("s1", "top", mask(0, 10, 0, 10), 0.9),
                entry("s2", "top", mask(20, 30, 20, 30), 0.8),
                entry("large", "top", mask(0, 40, 0, 40), 0.5),
            ]
        )
        self.assertEqual(
            statuses(out), {"s1": "duplicate", "s2": "duplicate", "large": "assigned"}
        )

    def test_iou_exactly_at_the_threshold_is_a_duplicate(self):
        a, b = mask(0, 10, 0, 10), mask(0, 10, 0, 5)  # IoU 50/100
        out = association.dedupe([entry("a", "top", a, 0.5), entry("b", "top", b, 0.9)])
        self.assertEqual(statuses(out), {"a": "duplicate", "b": "assigned"})
        self.assertIn("duplicate of", out[0]["reason"])
        # just below: nested, the larger one (a) stays
        out = association.dedupe(
            [entry("a", "top", a, 0.5), entry("b", "top", mask(0, 10, 0, 4), 0.9)]
        )
        self.assertEqual(statuses(out), {"a": "assigned", "b": "duplicate"})
        self.assertIn("nested", out[1]["reason"])

    def test_nest_share_exactly_at_the_threshold_is_nested(self):
        a, b = (
            mask(0, 10, 0, 10),
            mask(0, 10, 5, 20),
        )  # 50 shared of 100 (smaller); IoU 50/150
        out = association.dedupe([entry("a", "top", a, 0.9), entry("b", "top", b, 0.5)])
        self.assertEqual(
            statuses(out), {"a": "duplicate", "b": "assigned"}
        )  # b is larger
        self.assertIn("nested", out[0]["reason"])
        out = association.dedupe(
            [entry("a", "top", a, 0.9), entry("b", "top", mask(0, 10, 6, 21), 0.5)]
        )  # 40 shared
        self.assertEqual(statuses(out), {"a": "assigned", "b": "assigned"})

    def test_other_person_or_class_never_interacts(self):
        m = mask(0, 40, 0, 40)
        out = association.dedupe(
            [
                entry("a", "top", m, 0.9),
                entry("b", "top", m, 0.8, person_=1),
                entry("c", "outer", m, 0.7),
            ]
        )
        self.assertEqual(
            statuses(out), {"a": "assigned", "b": "assigned", "c": "assigned"}
        )

    def test_unknown_stays_unknown_and_never_blocks(self):
        m = mask(0, 40, 0, 40)
        out = association.dedupe(
            [
                entry("u", "top", m, 0.99, person_=None, status="unknown"),
                entry("a", "top", m, 0.5),
            ]
        )
        self.assertEqual(statuses(out), {"u": "unknown", "a": "assigned"})

    def test_equal_scores_are_decided_by_id_not_input_order(self):
        m = mask(0, 40, 0, 40)
        forward = [entry("a", "top", m, 0.7), entry("b", "top", m, 0.7)]
        self.assertEqual(
            statuses(association.dedupe(forward)), {"a": "assigned", "b": "duplicate"}
        )
        self.assertEqual(
            statuses(association.dedupe(forward[::-1])),
            {"b": "duplicate", "a": "assigned"},
        )

    def test_output_keeps_the_input_order(self):
        out = association.dedupe(
            [
                entry("b", "top", mask(0, 5, 0, 5), 0.2),
                entry("a", "top", mask(50, 60, 50, 60), 0.9),
            ]
        )
        self.assertEqual([e["id"] for e in out], ["b", "a"])


OLD_KEYS = {
    "id",
    "split_from",
    "class",
    "mask",
    "score",
    "person",
    "status",
    "share",
    "reason",
}


def side_by_side():
    """Left person columns 0-29, right person columns 47-76, both full height (box height 100).

    A bag spanning columns L..R-1 is L-30 px from the left person and 47-R px from the right one (touching is 0).
    """
    return [person(mask(0, 100, 0, 30)), person(mask(0, 100, 47, 77))]


def bag(left, right, top=40, bottom=60):
    return garment("bag", mask(top, bottom, left, right))


def one(g, people, **options):
    out = association.associate([g], people, **options)
    return out[0]


class ProximityTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(association.PROX_MAX, 0.08)
        self.assertEqual(association.PROX_MARGIN, 0.04)
        self.assertEqual(association.PROXIMITY_CLASSES, {"bag"})

    def test_bag_hanging_close_to_one_person_gets_that_person(self):
        out = one(
            bag(33, 40), [person(mask(0, 100, 0, 30))]
        )  # 3 px of a 100 px box: 3%
        self.assertEqual((out["status"], out["person"]), ("assigned", 0))
        self.assertEqual(out["reason"], association.PROXIMITY_ASSIGNED)
        self.assertEqual(out["share"], 0.0)
        self.assertAlmostEqual(out["distance"], 0.03)

    def test_bag_between_two_people_goes_to_the_nearer_by_more_than_the_margin(self):
        out = one(
            bag(33, 39), side_by_side()
        )  # 3 px to the left person, 8 px to the right: 0.05 apart
        self.assertEqual((out["status"], out["person"]), ("assigned", 0))
        out = one(bag(38, 44), side_by_side())  # 8 px left, 3 px right
        self.assertEqual((out["status"], out["person"]), ("assigned", 1))

    def test_equidistant_bag_stays_unknown_with_the_proximity_reason(self):
        out = one(bag(35, 42), side_by_side())  # 5 px and 5 px
        self.assertEqual((out["status"], out["person"]), ("unknown", None))
        self.assertEqual(out["reason"], "too close to call (proximity)")

    def test_bag_farther_than_prox_max_stays_unknown(self):
        out = one(bag(41, 44), [person(mask(0, 100, 0, 30))])  # 11 px
        self.assertEqual(
            (out["status"], out["reason"]), ("unknown", "no person owns it")
        )
        self.assertNotIn("distance", out)

    def test_exact_prox_max_passes_and_one_pixel_more_fails(self):
        people = [person(mask(0, 100, 0, 30))]
        self.assertEqual(one(bag(38, 44), people)["status"], "assigned")  # 8 px = 0.08
        self.assertEqual(one(bag(39, 44), people)["status"], "unknown")  # 9 px

    def test_exact_prox_margin_passes_and_one_pixel_less_fails(self):
        self.assertEqual(
            one(bag(34, 39), side_by_side())["person"], 0
        )  # 4 px vs 8 px: exactly 0.04 apart
        out = one(bag(35, 40), side_by_side())  # 5 px vs 7 px
        self.assertEqual(
            (out["status"], out["reason"]), ("unknown", "too close to call (proximity)")
        )

    def test_implausible_region_stays_unknown(self):
        out = one(
            bag(33, 40, top=0, bottom=10), [person(mask(0, 100, 0, 30))]
        )  # centroid 0.05 down the box
        self.assertEqual(
            (out["status"], out["reason"]), ("unknown", "no person owns it")
        )
        self.assertNotIn("distance", out)
        touching = one(
            bag(20, 40, top=0, bottom=10), [person(mask(0, 100, 0, 30))]
        )  # owned in part, wrong height
        self.assertEqual(
            (touching["status"], touching["reason"]), ("unknown", "implausible region")
        )
        self.assertNotIn("distance", touching)

    def test_only_candidates_plausible_for_the_bag_count(self):
        short = person(mask(0, 100, 47, 77), box=[47, 0, 77, 100])
        low = person(
            mask(0, 100, 0, 30), box=[0, 60, 30, 100]
        )  # box height 40: bag centroid above its box
        out = one(bag(33, 39), [low, short])
        self.assertEqual(
            (out["status"], out["person"]), ("assigned", 1)
        )  # the near one is implausible: not a candidate

    def test_touching_or_overlapping_is_distance_zero(self):
        people = [person(mask(0, 100, 0, 30))]
        touching = one(bag(30, 40), people)  # adjacent pixels
        self.assertEqual((touching["status"], touching["distance"]), ("assigned", 0.0))
        overlapping = one(
            bag(28, 50), people
        )  # 2 of 22 columns owned: share below MIN_SHARE
        self.assertEqual(
            (overlapping["status"], overlapping["distance"]), ("assigned", 0.0)
        )
        self.assertAlmostEqual(overlapping["share"], 2 / 22)

    def test_other_classes_are_untouched(self):
        people = [person(mask(0, 100, 0, 30))]
        for g in (
            garment("top", mask(40, 60, 33, 40)),
            garment("top", mask(40, 60, 20, 60)),
        ):  # none owned, 25% owned
            out = one(g, people)
            self.assertEqual(
                (out["status"], out["reason"]), ("unknown", "no person owns it")
            )
            self.assertNotIn("distance", out)

    def test_too_close_to_call_is_untouched(self):
        people = [person(mask(0, 100, 0, 70)), person(mask(0, 100, 75, 100))]
        out = one(
            garment("bag", mask(40, 50, 0, 100)), people, margin=0.5
        )  # shares 0.7 and 0.25
        self.assertEqual(
            (out["status"], out["reason"]), ("unknown", "too close to call")
        )

    def test_assigned_and_split_garments_are_untouched(self):
        owned = one(garment("bag", mask(40, 60, 0, 30)), two_people())
        self.assertEqual(
            (owned["status"], owned["person"], owned["reason"]),
            ("assigned", 0, "owned by this person at a plausible height"),
        )
        pants = association.associate(
            [garment("pants", mask(50, 90, 20, 80))], two_people()
        )
        self.assertEqual(len(pants), 2)
        for entry in (owned, *pants):
            self.assertEqual(set(entry), OLD_KEYS)

    def test_proximity_false_reproduces_the_old_results_exactly(self):
        garments = [
            bag(33, 40),
            garment("top", mask(40, 60, 0, 30)),
            bag(35, 42),
            garment("top", mask(40, 60, 33, 40)),
        ]
        old = association.associate(garments, side_by_side(), proximity=False)
        self.assertTrue(all(set(e) == OLD_KEYS for e in old))
        self.assertEqual(
            [old[n]["reason"] for n in (0, 2, 3)], ["no person owns it"] * 3
        )
        self.assertEqual((old[1]["status"], old[1]["person"]), ("assigned", 0))
        new = association.associate(garments, side_by_side())
        self.assertEqual(new[0]["status"], "assigned")
        self.assertEqual(new[2]["reason"], association.PROXIMITY_TIE)
        for n in (1, 3):
            for key in OLD_KEYS - {"mask"}:
                self.assertEqual(new[n][key], old[n][key])
            self.assertTrue(np.array_equal(new[n]["mask"], old[n]["mask"]))


class RegionGroupTest(unittest.TestCase):
    def test_every_class_has_a_group(self):
        self.assertEqual(set(association.REGION_GROUP), set(association.REGIONS))
        self.assertEqual(
            set(association.REGION_GROUP.values()),
            {"head", "upper", "lower", "full", "feet", "accessory"},
        )


if __name__ == "__main__":
    unittest.main()
