"""The street test set: split, fine types, query building and the segmenter street check."""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from unittest import mock

import numpy as np
from coolhunter_core.testing import (
    BoxSegmenter,
    MeanColourEmbedder,
    catalog_index,
    swatch_rows,
)
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import street_set
from coolhunter_core import catalog, fusion

SHAPE = (100, 80)  # height, width of the fake photos


def item(our_class, english="thing", ambiguous=False):
    return {
        "our_class": our_class,
        "english": english,
        "ambiguous": ambiguous,
        "kind": "mapped" if our_class else "unsupported",
    }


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
                self.assertIn(
                    article_type, catalog.ARTICLE_TYPE_TO_CLASS, (label, article_type)
                )

    def test_lookup(self):
        self.assertEqual(street_set.fine_types("jeans"), ["Jeans"])
        self.assertIn("Tshirts", street_set.fine_types("t-shirt"))

    def test_generic_and_unknown_labels_are_none(self):
        for label in (
            "shoes",
            "pants",
            "hat",
            "bag",
            "belt",
            "glasses",
            "no such label",
        ):
            self.assertIsNone(street_set.fine_types(label))

    def test_fine_types_stay_in_the_class_of_their_label(self):
        # a fine type must belong to one of the classes the street queries use
        for types in street_set.FINE_TYPES.values():
            self.assertTrue(
                {catalog.ARTICLE_TYPE_TO_CLASS[t] for t in types}
                <= set(street_set.STREET_CLASSES)
            )


class BuildQueriesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        # top and pants boxes big enough to crop, a dress (not a street class)
        self.segmenter = BoxSegmenter(
            [
                (0, 0.9, (10, 60, 10, 60)),
                (1, 0.8, (60, 100, 10, 60)),
                (2, 0.7, (5, 90, 5, 70)),
            ],
            SHAPE,
        )

    def build(self, snaps, people, **kwargs):
        return street_set.build_queries(
            snaps, people, self.segmenter, blank, "rect", self.out, **kwargs
        )

    def test_keeps_listed_classes_only_and_writes_crops(self):
        snaps = [snap(1, item("top", "t-shirt"), item("pants", "jeans"))]
        queries, stats = self.build(snaps, {"1": "single"})
        self.assertEqual(
            {q["our_class"] for q in queries}, {"top", "pants"}
        )  # the dress is dropped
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
        snaps = [
            snap(1, item("top", "t-shirt", ambiguous=True), item("pants", "jeans"))
        ]
        queries, _ = self.build(snaps, {"1": "single"})
        self.assertEqual([q["our_class"] for q in queries], ["pants"])

    def test_glasses_count_as_sunglasses_despite_the_ambiguous_flag(self):
        class WithGlasses(BoxSegmenter):
            names = MappingProxyType({**BoxSegmenter.names, 4: "sunglasses"})

        self.segmenter = WithGlasses(
            [(1, 0.8, (60, 100, 10, 60)), (4, 0.7, (5, 90, 5, 70))], SHAPE
        )
        snaps = [
            snap(
                1, item("sunglasses", "glasses", ambiguous=True), item("pants", "jeans")
            )
        ]
        queries, _ = self.build(snaps, {"1": "single"})
        self.assertEqual(
            sorted(q["our_class"] for q in queries), ["pants", "sunglasses"]
        )
        self.assertEqual(
            {q["our_class"]: q["label_english"] for q in queries}["sunglasses"],
            "glasses",
        )

    def test_label_is_the_first_non_ambiguous_item(self):
        snaps = [
            snap(
                1,
                item("top", "fleece", ambiguous=True),
                item("top", "shirt"),
                item("top", "hoodie"),
            )
        ]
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
        self.segmenter.detections = [
            (0, 0.9, (10, 15, 10, 15))
        ]  # 5 px box: under min_side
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
        self.assertEqual(
            test["top"],
            {"labelled": 3, "found": 2, "recall": 2 / 3, "unlisted_detections": 0},
        )
        self.assertEqual(
            test["pants"],
            {"labelled": 1, "found": 1, "recall": 1.0, "unlisted_detections": 0},
        )
        self.assertEqual(
            test["bag"],
            {"labelled": 0, "found": 0, "recall": None, "unlisted_detections": 1},
        )
        self.assertEqual(
            result["dev"]["top"],
            {"labelled": 1, "found": 0, "recall": 0.0, "unlisted_detections": 0},
        )

    def test_multi_snaps_are_ignored_and_missing_people_is_an_error(self):
        snaps = [snap(1, item("top")), snap(2, item("top"))]
        result = street_set.segmenter_check(
            snaps, {"1": "single", "2": "multi"}, {1: ["top"], 2: []}
        )
        total = sum(split["top"]["labelled"] for split in result.values())
        self.assertEqual(total, 1)
        with self.assertRaises(ValueError):
            street_set.segmenter_check(snaps, {"1": "single"}, {1: [], 2: []})


def query(garment_id, our_class, split="test", crop_path=None):
    return {
        "garment_id": garment_id,
        "snap": int(garment_id.split("-")[0]),
        "split": split,
        "our_class": our_class,
        "label_english": "x",
        "fine_types": None,
        "crop": crop_path or f"crops/{garment_id}.jpg",
        "score": 0.9,
    }


class SampleGarmentsTest(unittest.TestCase):
    def setUp(self):
        self.queries = (
            [query(f"{n}-top", "top") for n in range(30)]
            + [query(f"{n}-pants", "pants") for n in range(100, 120)]
            + [query("200-belt", "belt")]
            + [query(f"{n}-bag", "bag") for n in (300, 301)]
            + [query(f"{n}-top", "top", split="dev") for n in range(400, 410)]
        )

    def test_test_split_only_and_n_total(self):
        sample = street_set.sample_garments(self.queries, n=20)
        self.assertEqual(len(sample), 20)
        self.assertTrue(all(q["split"] == "test" for q in sample))
        self.assertEqual(len({q["garment_id"] for q in sample}), 20)

    def test_at_least_two_per_class_and_never_more_than_available(self):
        sample = street_set.sample_garments(self.queries, n=6)
        counts = {
            c: sum(q["our_class"] == c for q in sample)
            for c in ("top", "pants", "belt", "bag")
        }
        self.assertEqual(counts["belt"], 1)  # only one exists
        self.assertGreaterEqual(counts["top"], 2)
        self.assertGreaterEqual(counts["pants"], 2)
        self.assertEqual(counts["bag"], 2)

    def test_all_when_n_exceeds_the_available(self):
        self.assertEqual(
            len(street_set.sample_garments(self.queries, n=1000)), 30 + 20 + 1 + 2
        )

    def test_deterministic_and_seeded(self):
        first = street_set.sample_garments(self.queries, n=15, seed=3)
        self.assertEqual(
            first,
            street_set.sample_garments(list(reversed(self.queries)), n=15, seed=3),
        )
        self.assertNotEqual(
            [q["garment_id"] for q in first],
            [
                q["garment_id"]
                for q in street_set.sample_garments(self.queries, n=15, seed=4)
            ],
        )

    def test_follows_class_sizes(self):
        sample = street_set.sample_garments(self.queries, n=20)
        self.assertGreater(
            sum(q["our_class"] == "top" for q in sample),
            sum(q["our_class"] == "pants" for q in sample) - 1,
        )

    def test_exclude_skips_those_garments(self):
        first = street_set.sample_garments(self.queries, n=15, seed=3)
        skip = {q["garment_id"] for q in first}
        again = street_set.sample_garments(self.queries, n=15, seed=4, exclude=skip)
        self.assertEqual(len(again), 15)
        self.assertFalse(skip & {q["garment_id"] for q in again})

    def test_empty_exclude_changes_nothing(self):
        self.assertEqual(
            street_set.sample_garments(self.queries, n=15, seed=3),
            street_set.sample_garments(self.queries, n=15, seed=3, exclude=frozenset()),
        )

    def test_exclude_can_exhaust_a_class(self):
        sample = street_set.sample_garments(
            self.queries, n=1000, exclude={"200-belt", "300-bag", "301-bag"}
        )
        self.assertEqual({q["our_class"] for q in sample}, {"top", "pants"})


class InvertedColourEmbedder:
    """A second fake model that looks at the distance from mid grey, so its top results differ from mean colour."""

    name = "inverted"

    def embed(self, images):
        vectors = np.stack(
            [
                np.abs(
                    np.asarray(im.convert("RGB"), dtype=np.float32).mean(axis=(0, 1))
                    - 128
                )
                + 1e-3
                for im in images
            ]
        )
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(
            np.float32
        )


def candidates_of(key):
    """The candidate entries of key.json, without its _meta record."""
    return {cid: entry for cid, entry in key.items() if cid != street_set.META}


class PoolFixture:
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shades = [(250 - 25 * n, 20 + 25 * n, 60 + 10 * n) for n in range(8)]
        specs = [
            (n, shade, "Tshirts", "top", f"c{n}") for n, shade in enumerate(shades)
        ]
        specs += [
            (100 + n, shade, "Jeans", "pants", f"p{n}")
            for n, shade in enumerate(shades[:4])
        ]
        (self.root / "catalog").mkdir()
        self.rows = swatch_rows(self.root / "catalog", specs)
        self.embedders = {
            "meancolour": MeanColourEmbedder(),
            "inverted": InvertedColourEmbedder(),
        }
        self.indexes = {
            name: catalog_index(e, self.rows) for name, e in self.embedders.items()
        }
        self.out = self.root / "street"
        self.sample = [
            query("1-top", "top"),
            query("2-top", "top"),
            query("3-pants", "pants"),
        ]
        self.crops = {
            "1-top": (60, 200, 100),
            "2-top": (60, 200, 100),
            "3-pants": (60, 20, 160),
        }

    def build(self, top=3, seed=0):
        def load(q):
            return Image.new("RGB", (30, 30), self.crops[q["garment_id"]])

        return street_set.build_pool(
            self.sample,
            self.embedders,
            self.indexes,
            self.rows,
            load,
            self.out,
            top=top,
            seed=seed,
        )


class BuildPoolTest(PoolFixture, unittest.TestCase):
    def test_union_of_each_models_top_results_class_filtered(self):
        pool, _ = self.build(top=3)
        by_id = {g["garment_id"]: g for g in pool["garments"]}
        top_rows = {
            n: {
                int(p)
                for p in street_set.search(
                    self.indexes[n],
                    e.embed([Image.new("RGB", (30, 30), self.crops["1-top"])]),
                    3,
                    subset=street_set.rows_by_class(
                        [r["our_class"] for r in self.rows]
                    )["top"],
                )[0][0]
            }
            for n, e in self.embedders.items()
        }
        self.assertEqual(
            len(by_id["1-top"]["candidates"]),
            len(top_rows["meancolour"] | top_rows["inverted"]),
        )
        self.assertGreater(
            len(by_id["1-top"]["candidates"]), 3
        )  # the two models disagree
        self.assertEqual(
            len(by_id["3-pants"]["candidates"]), 4
        )  # class has 4 rows; every one is a candidate

    def test_shared_catalog_row_gets_one_cid(self):
        pool, key = self.build()
        cids = [c["cid"] for g in pool["garments"] for c in g["candidates"]]
        key = candidates_of(key)
        self.assertEqual(len(key), len(set(cids)))
        first, second = (g for g in pool["garments"] if g["our_class"] == "top")
        self.assertEqual(
            {c["cid"] for c in first["candidates"]},
            {c["cid"] for c in second["candidates"]},
        )  # same crop
        self.assertEqual(len({v["row_id"] for v in key.values()}), len(key))
        for cid in key:
            self.assertTrue((self.out / "candidates" / f"{cid}.jpg").is_file())

    def test_hits_record_each_models_rank(self):
        _, key = self.build(top=3)
        key = candidates_of(key)
        ranks = [
            h
            for entry in key.values()
            for per_garment in entry["hits"].values()
            for h in per_garment.values()
        ]
        self.assertTrue(ranks)
        self.assertTrue(all(1 <= r <= 3 for r in ranks))
        best = next(
            cid
            for cid, e in key.items()
            if e["hits"].get("1-top", {}).get("meancolour") == 1
        )
        self.assertEqual(
            key[best]["row_id"], 7
        )  # the greenest swatch is the closest to the crop

    def test_shuffle_is_deterministic_and_seeded(self):
        first, _ = self.build(seed=5)
        again, _ = self.build(seed=5)
        self.assertEqual(first, again)
        other, _ = self.build(seed=6)
        self.assertNotEqual(first, other)

    def test_pool_file_carries_no_model_name_rank_or_score(self):
        self.build()
        text = (self.out / "pool.json").read_text()
        for word in ("meancolour", "inverted", "rank", "score", "hits", "row_id"):
            self.assertNotIn(word, text)
        self.assertEqual(set(json.loads(text)), {"garments"})
        self.assertEqual(
            set(json.loads(text)["garments"][0]),
            {"garment_id", "our_class", "crop", "candidates"},
        )
        self.assertTrue((self.out / "key.json").is_file())

    def test_key_records_the_seed_and_the_embedders_pooled_per_garment(self):
        _, key = self.build(seed=4)
        self.assertEqual(
            key[street_set.META],
            {
                "seeds": [4],
                "pooled": {
                    g["garment_id"]: ["inverted", "meancolour"] for g in self.sample
                },
            },
        )

    def test_cid_numbering_does_not_follow_the_first_models_order(self):
        _, key = self.build(top=3)
        key = candidates_of(key)
        by_cid = sorted(key)
        firsts = [
            cid
            for cid in by_cid
            if key[cid]["hits"].get("1-top", {}).get("meancolour") == 1
        ]
        self.assertGreater(len(key), 3)
        self.assertNotEqual(by_cid[: len(firsts)], firsts)


class ExtendPoolTest(PoolFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.sample = [query("1-top", "top"), query("3-pants", "pants")]
        self.queries = self.sample + [
            query("2-top", "top"),
            query("4-pants", "pants"),
            query("5-top", "top", split="dev"),
        ]
        self.crops.update({"4-pants": (70, 30, 150)})
        self.judgments = self.out / "judgments.json"

    def load(self, q):
        return Image.new("RGB", (30, 30), self.crops[q["garment_id"]])

    def extend(self, n=2, seed=1, embedders=None, top=3):
        names = embedders or list(self.embedders)
        return street_set.extend_pool(
            self.queries,
            n,
            {k: self.embedders[k] for k in names},
            {k: self.indexes[k] for k in names},
            self.rows,
            self.load,
            self.out,
            top=top,
            seed=seed,
        )

    def read(self, name):
        return json.loads((self.out / name).read_text())

    def test_existing_cids_images_and_garments_stay_and_new_ones_follow_the_maximum(
        self,
    ):
        old_pool, old_key = self.build(top=3)
        old_images = {
            c: (self.out / "candidates" / f"{c}.jpg").read_bytes()
            for c in old_key
            if c != street_set.META
        }
        self.judgments.write_text('{"1-top": {"x": 1}}')
        pool, key = self.extend()
        self.assertEqual(self.read("pool.json"), pool)
        self.assertEqual(
            pool["garments"][: len(old_pool["garments"])], old_pool["garments"]
        )
        self.assertEqual(
            [g["garment_id"] for g in pool["garments"][2:]], ["2-top", "4-pants"]
        )
        for cid, entry in old_key.items():
            if cid == street_set.META:
                continue
            self.assertEqual(key[cid]["row_id"], entry["row_id"])
            self.assertEqual(
                (self.out / "candidates" / f"{cid}.jpg").read_bytes(), old_images[cid]
            )
            for garment, hits in entry["hits"].items():
                self.assertEqual(key[cid]["hits"][garment], hits)
        top = max(c for c in old_key if c != street_set.META)
        self.assertTrue(
            all(c > top for c in key if c != street_set.META and c not in old_key)
        )
        self.assertEqual(self.judgments.read_text(), '{"1-top": {"x": 1}}')

    def test_a_row_already_pooled_reuses_its_cid(self):
        _, old_key = self.build(top=3)
        pool, key = self.extend()
        old_cid = {e["row_id"]: c for c, e in old_key.items() if c != street_set.META}
        rows_of = {c: e["row_id"] for c, e in key.items() if c != street_set.META}
        self.assertEqual(
            len(rows_of), len(set(rows_of.values()))
        )  # still one cid per row
        new_top = next(
            g for g in pool["garments"] if g["garment_id"] == "2-top"
        )  # same crop as 1-top: all rows reused
        self.assertTrue(
            all(c["cid"] == old_cid[rows_of[c["cid"]]] for c in new_top["candidates"])
        )
        self.assertTrue(
            any(
                "2-top" in key[c["cid"]]["hits"] and "1-top" in key[c["cid"]]["hits"]
                for c in new_top["candidates"]
            )
        )

    def test_only_new_garments_test_split_and_no_repeats(self):
        self.build()
        pool, _ = self.extend(n=10)
        ids = [g["garment_id"] for g in pool["garments"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("5-top", ids)  # dev split
        self.assertEqual(sorted(ids), ["1-top", "2-top", "3-pants", "4-pants"])

    def test_pool_stays_free_of_model_names_and_key_records_seeds_and_pooled_models(
        self,
    ):
        self.build(seed=0)
        self.extend(seed=1, embedders=["inverted"])
        text = (self.out / "pool.json").read_text()
        for word in (
            "meancolour",
            "inverted",
            "rank",
            "score",
            "hits",
            "row_id",
            "seeds",
            "pooled",
        ):
            self.assertNotIn(word, text)
        meta = self.read("key.json")[street_set.META]
        self.assertEqual(meta["seeds"], [0, 1])
        self.assertEqual(
            meta["pooled"],
            {
                "1-top": ["inverted", "meancolour"],
                "3-pants": ["inverted", "meancolour"],
                "2-top": ["inverted"],
                "4-pants": ["inverted"],
            },
        )
        hits = [
            m
            for e in candidates_of(self.read("key.json")).values()
            for g in ("2-top", "4-pants")
            for m in e["hits"].get(g, {})
        ]
        self.assertEqual(set(hits), {"inverted"})

    def test_reusing_a_seed_fails_clearly(self):
        self.build(seed=0)
        with self.assertRaisesRegex(ValueError, "seed 0 was already used"):
            self.extend(seed=0)
        self.extend(seed=1)
        with self.assertRaisesRegex(ValueError, "seed 1 was already used"):
            self.extend(seed=1)

    def test_a_key_without_recorded_seeds_counts_as_seed_0(self):
        self.build(seed=0)
        key = self.read("key.json")
        del key[street_set.META]
        (self.out / "key.json").write_text(json.dumps(key))
        with self.assertRaisesRegex(ValueError, "seed 0"):
            self.extend(seed=0)
        pool, _ = self.extend(seed=2)
        self.assertEqual(len(pool["garments"]), 4)

    def test_extend_is_deterministic(self):
        self.build()
        first, _ = self.extend(seed=5)
        self.build()
        again, _ = self.extend(seed=5)
        self.assertEqual(first, again)

    def test_files_are_replaced_atomically(self):
        self.build()
        with mock.patch.object(street_set.os, "replace", wraps=os.replace) as replace:
            self.extend()
        self.assertEqual(
            {Path(c.args[1]).name for c in replace.call_args_list},
            {"pool.json", "key.json"},
        )
        self.assertEqual(sorted(p.name for p in self.out.glob("*.tmp")), [])


class AddFusedPoolTest(PoolFixture, unittest.TestCase):
    """The rrf pooling: new candidates are added to the garments already pooled, nothing existing moves."""

    def setUp(self):
        super().setUp()
        self.sample = [query("1-top", "top"), query("3-pants", "pants")]
        self.queries = self.sample + [query("2-top", "top")]
        self.judgments = self.out / "judgments.json"

    def load(self, q):
        return Image.new("RGB", (30, 30), self.crops[q["garment_id"]])

    def add(self, seed=1, top=4, depth=8, k=60, embedders=None):
        names = embedders or list(self.embedders)
        return street_set.add_fused_pool(
            self.queries,
            {n: self.embedders[n] for n in names},
            {n: self.indexes[n] for n in names},
            self.rows,
            self.load,
            self.out,
            top=top,
            seed=seed,
            depth=depth,
            k=k,
        )

    def read(self, name):
        return json.loads((self.out / name).read_text())

    def expected_fused(self, garment, top=4, depth=8):
        crop = self.crops[garment]
        our_class = next(
            q["our_class"] for q in self.queries if q["garment_id"] == garment
        )
        subset = street_set.rows_by_class([r["our_class"] for r in self.rows])[
            our_class
        ]
        vectors = {
            n: e.embed([Image.new("RGB", (30, 30), crop)])
            for n, e in self.embedders.items()
        }
        return fusion.fused_top(self.indexes, vectors, subset, depth=depth, top=top)

    def test_existing_candidates_keep_their_cids_order_and_images_and_new_ones_come_last(
        self,
    ):
        old_pool, old_key = self.build(top=1)
        old_images = {
            c: (self.out / "candidates" / f"{c}.jpg").read_bytes()
            for c in candidates_of(old_key)
        }
        self.judgments.write_text('{"1-top": {"c0001": 1}}')
        pool, key, _ = self.add()
        self.assertEqual(self.read("pool.json"), pool)
        self.assertEqual(
            [g["garment_id"] for g in pool["garments"]], ["1-top", "3-pants"]
        )
        top = max(candidates_of(old_key))
        for old, new in zip(old_pool["garments"], pool["garments"]):
            kept = len(old["candidates"])
            self.assertEqual(new["candidates"][:kept], old["candidates"])
            self.assertGreater(len(new["candidates"]), kept)
            self.assertTrue(all(c["cid"] > top for c in new["candidates"][kept:]))
        for cid, entry in candidates_of(old_key).items():
            self.assertEqual(
                (self.out / "candidates" / f"{cid}.jpg").read_bytes(), old_images[cid]
            )
            self.assertEqual(key[cid]["row_id"], entry["row_id"])
            for garment, hits in entry["hits"].items():
                self.assertEqual(
                    {m: r for m, r in key[cid]["hits"][garment].items() if m != "rrf"},
                    hits,
                )
        self.assertEqual(self.judgments.read_text(), '{"1-top": {"c0001": 1}}')
        for cid in candidates_of(key):
            self.assertTrue((self.out / "candidates" / f"{cid}.jpg").is_file())

    def test_the_fused_top_is_recorded_as_rrf_ranks_and_pooled(self):
        self.build(top=1)
        pool, key, _ = self.add()
        for garment in ("1-top", "3-pants"):
            ranked = {
                key[c["cid"]]["row_id"]: key[c["cid"]]["hits"][garment]["rrf"]
                for c in next(
                    g for g in pool["garments"] if g["garment_id"] == garment
                )["candidates"]
                if "rrf" in key[c["cid"]]["hits"][garment]
            }
            expected = [self.rows[p]["id"] for p in self.expected_fused(garment)]
            self.assertEqual(sorted(ranked, key=ranked.get), expected)
            self.assertEqual(sorted(ranked.values()), list(range(1, len(expected) + 1)))
        self.assertEqual(
            key[street_set.META]["pooled"],
            {
                "1-top": ["inverted", "meancolour", "rrf"],
                "3-pants": ["inverted", "meancolour", "rrf"],
            },
        )
        self.assertEqual(key[street_set.META]["seeds"], [0, 1])

    def test_a_row_already_a_candidate_of_the_garment_is_not_duplicated(self):
        self.build(
            top=4
        )  # the old pool already holds every row the fused top 4 can pick for the pants
        pool, key, _ = self.add(top=4)
        for garment in pool["garments"]:
            cids = [c["cid"] for c in garment["candidates"]]
            self.assertEqual(len(cids), len(set(cids)))
            rows = [key[c]["row_id"] for c in cids]
            self.assertEqual(len(rows), len(set(rows)))
        self.assertEqual(
            len(
                next(g for g in pool["garments"] if g["garment_id"] == "3-pants")[
                    "candidates"
                ]
            ),
            4,
        )

    def test_a_row_pooled_for_another_garment_reuses_its_cid_and_is_appended(self):
        _, old_key = self.build(top=1)
        old_cid = {e["row_id"]: c for c, e in candidates_of(old_key).items()}
        _, key, _ = self.add()
        self.assertEqual(
            {
                e["row_id"]: c
                for c, e in candidates_of(key).items()
                if c in old_cid.values()
            },
            old_cid,
        )
        rows_of = [e["row_id"] for e in candidates_of(key).values()]
        self.assertEqual(len(rows_of), len(set(rows_of)))  # still one cid per row

    def test_new_candidates_are_shuffled_among_themselves_deterministically(self):
        self.build(top=1)
        first, _, _ = self.add(seed=5)
        self.build(top=1)
        again, _, _ = self.add(seed=5)
        self.assertEqual(first, again)
        self.build(top=1)
        other, _, _ = self.add(seed=6)
        self.assertNotEqual(first, other)

    def test_pool_stays_free_of_model_names_ranks_and_scores(self):
        self.build(top=1)
        self.add()
        text = (self.out / "pool.json").read_text()
        for word in (
            "meancolour",
            "inverted",
            "rrf",
            "rank",
            "score",
            "hits",
            "row_id",
            "seeds",
            "pooled",
        ):
            self.assertNotIn(word, text)

    def test_reports_how_many_candidates_need_judging_and_garments_affected(self):
        old_pool, _ = self.build(top=1)
        pool, _, stats = self.add()
        added = sum(
            len(n["candidates"]) - len(o["candidates"])
            for o, n in zip(old_pool["garments"], pool["garments"])
        )
        affected = sum(
            len(n["candidates"]) > len(o["candidates"])
            for o, n in zip(old_pool["garments"], pool["garments"])
        )
        self.assertEqual(
            stats, {"new_candidates": added, "garments": affected, "pooled": 2}
        )
        self.assertGreater(added, 0)

    def test_nothing_new_when_the_old_pool_already_covers_the_fused_top(self):
        self.build(top=8)
        before = self.read("pool.json")
        pool, _, stats = self.add(top=4)
        self.assertEqual(pool, before)
        self.assertEqual((stats["new_candidates"], stats["garments"]), (0, 0))

    def test_reusing_a_seed_fails_clearly_and_changes_nothing(self):
        self.build(top=1, seed=0)
        before = (self.read("pool.json"), self.read("key.json"))
        with self.assertRaisesRegex(ValueError, "seed 0 was already used"):
            self.add(seed=0)
        self.assertEqual((self.read("pool.json"), self.read("key.json")), before)
        self.add(seed=1)
        with self.assertRaisesRegex(ValueError, "seed 1 was already used"):
            self.add(seed=1)

    def test_garments_already_pooled_with_rrf_are_skipped(self):
        self.build(top=1)
        self.add(seed=1)
        key = self.read("key.json")
        pool = self.read("pool.json")
        _, _, stats = self.add(seed=2)
        self.assertEqual(
            (self.read("pool.json"), self.read("key.json")["_meta"]["seeds"]),
            (pool, [0, 1, 2]),
        )
        self.assertEqual((stats["pooled"], stats["new_candidates"]), (0, 0))
        self.assertEqual(
            {c: e for c, e in self.read("key.json").items() if c != street_set.META},
            {c: e for c, e in key.items() if c != street_set.META},
        )

    def test_a_pooled_garment_missing_from_queries_is_an_error(self):
        self.build(top=1)
        self.queries = [q for q in self.queries if q["garment_id"] != "3-pants"]
        with self.assertRaisesRegex(ValueError, "3-pants"):
            self.add()

    def test_files_are_replaced_atomically(self):
        self.build(top=1)
        with mock.patch.object(street_set.os, "replace", wraps=os.replace) as replace:
            self.add()
        self.assertEqual(
            {Path(c.args[1]).name for c in replace.call_args_list},
            {"pool.json", "key.json"},
        )
        self.assertEqual(sorted(p.name for p in self.out.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
