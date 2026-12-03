"""The street test set: split, fine types, query building and the segmenter street check."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from embedder_fakes import BoxSegmenter
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import catalog
import street_set

SHAPE = (100, 80)  # height, width of the fake photos


def item(our_class, english="thing", ambiguous=False):
    return {"our_class": our_class, "english": english, "ambiguous": ambiguous, "kind": "mapped" if our_class else "unsupported"}


def snap(snap_id, *items):
    return {"id": snap_id, "items": list(items)}


def blank(_path):
    return Image.new("RGB", (SHAPE[1], SHAPE[0]), (90, 120, 150))


class SplitTest(unittest.TestCase):
    def test_deterministic_and_order_independent(self):
        ids = list(range(1000, 1089))
        self.assertEqual(street_set.split(ids), street_set.split(list(reversed(ids))))

    def test_25_dev_and_64_test_on_89_ids(self):
        result = street_set.split(range(1000, 1089))
        self.assertEqual(sum(v == "dev" for v in result.values()), 25)
        self.assertEqual(sum(v == "test" for v in result.values()), 64)

    def test_dev_are_the_first_25_by_sha1(self):
        import hashlib

        ids = list(range(50))
        order = sorted(ids, key=lambda i: hashlib.sha1(str(i).encode()).hexdigest())
        result = street_set.split(ids)
        self.assertEqual({i for i in ids if result[i] == "dev"}, set(order[:25]))

    def test_fewer_than_25_ids_are_all_dev(self):
        self.assertEqual(set(street_set.split([5, 6, 7]).values()), {"dev"})

    def test_empty(self):
        self.assertEqual(street_set.split([]), {})


class FineTypesTest(unittest.TestCase):
    def test_every_type_exists_in_the_catalog_map(self):
        for label, types in street_set.FINE_TYPES.items():
            for article_type in types:
                self.assertIn(article_type, catalog.ARTICLE_TYPE_TO_CLASS, (label, article_type))

    def test_lookup(self):
        self.assertEqual(street_set.fine_types("jeans"), ["Jeans"])
        self.assertIn("Tshirts", street_set.fine_types("t-shirt"))

    def test_generic_and_unknown_labels_are_none(self):
        for label in ("shoes", "pants", "hat", "bag", "belt", "glasses", "no such label"):
            self.assertIsNone(street_set.fine_types(label))

    def test_fine_types_stay_in_the_class_of_their_label(self):
        # a fine type must belong to one of the classes the street queries use
        for types in street_set.FINE_TYPES.values():
            self.assertTrue({catalog.ARTICLE_TYPE_TO_CLASS[t] for t in types} <= set(street_set.STREET_CLASSES))


class BuildQueriesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        # top and pants boxes big enough to crop, a dress (not a street class)
        self.segmenter = BoxSegmenter(
            [(0, 0.9, (10, 60, 10, 60)), (1, 0.8, (60, 100, 10, 60)), (2, 0.7, (5, 90, 5, 70))], SHAPE
        )

    def build(self, snaps, people, **kwargs):
        return street_set.build_queries(snaps, people, self.segmenter, blank, "rect", self.out, **kwargs)

    def test_keeps_listed_classes_only_and_writes_crops(self):
        snaps = [snap(1, item("top", "t-shirt"), item("pants", "jeans"))]
        queries, stats = self.build(snaps, {"1": "single"})
        self.assertEqual({q["our_class"] for q in queries}, {"top", "pants"})  # the dress is dropped
        top = next(q for q in queries if q["our_class"] == "top")
        self.assertEqual(top["garment_id"], "1-top")
        self.assertEqual(top["label_english"], "t-shirt")
        self.assertEqual(top["fine_types"], street_set.fine_types("t-shirt"))
        self.assertEqual(top["snap"], 1)
        self.assertEqual(top["crop"], "crops/1-top.jpg")
        self.assertIn(top["split"], ("dev", "test"))
        self.assertAlmostEqual(top["score"], 0.9, places=5)
        self.assertTrue((self.out / "crops" / "1-top.jpg").is_file())
        self.assertEqual(stats["skipped_crops"], 0)

    def test_a_detected_class_the_snap_does_not_list_is_not_a_query(self):
        queries, _ = self.build([snap(1, item("top", "t-shirt"))], {"1": "single"})
        self.assertEqual([q["our_class"] for q in queries], ["top"])

    def test_class_with_only_ambiguous_items_is_dropped(self):
        snaps = [snap(1, item("top", "t-shirt", ambiguous=True), item("pants", "jeans"))]
        queries, _ = self.build(snaps, {"1": "single"})
        self.assertEqual([q["our_class"] for q in queries], ["pants"])

    def test_label_is_the_first_non_ambiguous_item(self):
        snaps = [snap(1, item("top", "fleece", ambiguous=True), item("top", "shirt"), item("top", "hoodie"))]
        queries, _ = self.build(snaps, {"1": "single"})
        self.assertEqual(queries[0]["label_english"], "shirt")

    def test_multi_and_untagged_none_snaps_are_excluded(self):
        snaps = [snap(1, item("top")), snap(2, item("top")), snap(3, item("top"))]
        queries, _ = self.build(snaps, {"1": "single", "2": "multi", "3": "none"})
        self.assertEqual([q["snap"] for q in queries], [1])

    def test_snap_missing_from_people_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "7"):
            self.build([snap(7, item("top"))], {})

    def test_skipped_crops_are_counted_and_left_out(self):
        self.segmenter.detections = [(0, 0.9, (10, 15, 10, 15))]  # 5 px box: under min_side
        queries, stats = self.build([snap(1, item("top"))], {"1": "single"})
        self.assertEqual(queries, [])
        self.assertEqual(stats["skipped_crops"], 1)
        self.assertFalse((self.out / "crops" / "1-top.jpg").exists())

    def test_generic_label_has_no_fine_types(self):
        queries, _ = self.build([snap(1, item("pants", "pants"))], {"1": "single"})
        self.assertIsNone(queries[0]["fine_types"])

    def test_stats_carry_detected_classes_per_snap(self):
        _, stats = self.build([snap(1, item("top"))], {"1": "single"})
        self.assertEqual(sorted(stats["detected"][1]), ["dress", "pants", "top"])


class SegmenterCheckTest(unittest.TestCase):
    def test_numbers_on_a_hand_made_example(self):
        ids = list(range(100, 130))  # 25 dev, 5 test
        by_split = street_set.split(ids)
        dev_ids = [i for i in ids if by_split[i] == "dev"]
        a, b, c, d, e = [i for i in ids if by_split[i] == "test"]
        special = {
            a: snap(a, item("top"), item("pants")),
            b: snap(b, item("top"), item("pants", ambiguous=True)),
            c: snap(c, item("top")),
            d: snap(d, item("footwear")),
            e: snap(e, item("footwear")),
        }
        snaps = [special.get(i, snap(i, item("footwear"))) for i in ids]
        snaps[ids.index(dev_ids[0])] = snap(dev_ids[0], item("top"))
        people = {str(i): "single" for i in ids}
        # a finds top and pants; b finds nothing; c finds top and an unlisted bag; the dev snap finds nothing
        detections = {i: [] for i in ids}
        detections.update({a: ["top", "pants"], c: ["top", "bag"]})
        result = street_set.segmenter_check(snaps, people, detections)
        test = result["test"]
        self.assertEqual(test["top"], {"labelled": 3, "found": 2, "recall": 2 / 3, "unlisted_detections": 0})
        self.assertEqual(test["pants"], {"labelled": 1, "found": 1, "recall": 1.0, "unlisted_detections": 0})
        self.assertEqual(test["bag"], {"labelled": 0, "found": 0, "recall": None, "unlisted_detections": 1})
        self.assertEqual(result["dev"]["top"], {"labelled": 1, "found": 0, "recall": 0.0, "unlisted_detections": 0})

    def test_multi_snaps_are_ignored_and_missing_people_is_an_error(self):
        snaps = [snap(1, item("top")), snap(2, item("top"))]
        result = street_set.segmenter_check(snaps, {"1": "single", "2": "multi"}, {1: ["top"], 2: []})
        total = sum(split["top"]["labelled"] for split in result.values())
        self.assertEqual(total, 1)
        with self.assertRaises(ValueError):
            street_set.segmenter_check(snaps, {"1": "single"}, {1: [], 2: []})


if __name__ == "__main__":
    unittest.main()
