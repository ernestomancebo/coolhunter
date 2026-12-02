"""Experiment A: type agreement over a hand-built index and the perturbation test."""

import math
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import eval_a
import faiss
import index as idx  # noqa: F401  (sets the OpenMP environment before faiss and torch load)

REAL_PERTURB = eval_a.perturb


def angle_vectors(degrees):
    rad = np.radians(np.asarray(degrees, dtype=np.float32))
    return np.stack([np.cos(rad), np.sin(rad)], axis=1).astype(np.float32)


def make_index(vectors):
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(np.ascontiguousarray(vectors, dtype=np.float32))
    return index


class TypeAgreementByClassTest(unittest.TestCase):
    def setUp(self):
        self.index = make_index(angle_vectors([0, 20, 40, 60]))
        self.classes = ["top", "pants", "top", "pants"]

    def test_groups_queries_and_matches_type_agreement_per_class(self):
        vectors = angle_vectors([0, 90, 10])
        names = ["top", "pants", "top"]
        out = eval_a.type_agreement_by_class(self.index, self.classes, vectors, names, ks=(1, 2), filtered=False)
        self.assertEqual(set(out), {"top", "pants"})
        self.assertEqual(out["top"], eval_a.type_agreement(self.index, self.classes, vectors[[0, 2]], ["top"] * 2, (1, 2), False))
        self.assertEqual(out["pants"], eval_a.type_agreement(self.index, self.classes, vectors[[1]], ["pants"], (1, 2), False))

    def test_class_missing_from_the_catalog_is_none(self):
        out = eval_a.type_agreement_by_class(self.index, self.classes, angle_vectors([0, 5]), ["top", "dress"], ks=(1,))
        self.assertEqual(out["dress"], {1: None})
        self.assertEqual(out["top"], {1: 1.0})

    def test_no_queries(self):
        out = eval_a.type_agreement_by_class(self.index, self.classes, angle_vectors([]).reshape(0, 2), [])
        self.assertEqual(out, {})


class TypeAgreementTest(unittest.TestCase):
    def setUp(self):
        # rows at 0, 20, 40, 60 degrees; a query at 0 ranks them 0, 1, 2, 3
        self.index = make_index(angle_vectors([0, 20, 40, 60]))
        self.classes = ["top", "pants", "top", "pants"]

    def test_unfiltered_shares(self):
        out = eval_a.type_agreement(
            self.index, self.classes, angle_vectors([0]), ["top"], ks=(1, 2, 3, 4), filtered=False
        )
        self.assertEqual(out[1], 1.0)
        self.assertEqual(out[2], 0.5)
        self.assertAlmostEqual(out[3], 2 / 3)
        self.assertEqual(out[4], 0.5)

    def test_unfiltered_mean_over_queries(self):
        out = eval_a.type_agreement(
            self.index, self.classes, angle_vectors([0, 90]), ["top", "pants"], ks=(1, 2), filtered=False
        )
        # the pants query at 90 degrees ranks rows 3, 2, 1, 0
        self.assertEqual(out[1], 1.0)
        self.assertEqual(out[2], 0.5)

    def test_filtered_is_one_where_class_has_enough_items(self):
        out = eval_a.type_agreement(self.index, self.classes, angle_vectors([0]), ["top"], ks=(1, 2), filtered=True)
        self.assertEqual(out, {1: 1.0, 2: 1.0})

    def test_filtered_does_not_penalise_a_small_class(self):
        out = eval_a.type_agreement(self.index, self.classes, angle_vectors([0]), ["top"], ks=(5,), filtered=True)
        self.assertEqual(out[5], 1.0)

    def test_missing_class_is_none_not_zero(self):
        for filtered in (True, False):
            out = eval_a.type_agreement(
                self.index, self.classes, angle_vectors([0]), ["skirt"], ks=(1, 5), filtered=filtered
            )
            self.assertEqual(out, {1: None, 5: None})

    def test_missing_class_is_excluded_from_the_mean(self):
        for filtered in (True, False):
            out = eval_a.type_agreement(
                self.index, self.classes, angle_vectors([0, 0]), ["top", "skirt"], ks=(1,), filtered=filtered
            )
            self.assertEqual(out[1], 1.0)

    def test_none_catalog_classes_never_match(self):
        index = make_index(angle_vectors([0, 20]))
        out = eval_a.type_agreement(index, [None, "top"], angle_vectors([0]), ["top"], ks=(1,), filtered=False)
        self.assertEqual(out[1], 0.0)

    def test_default_is_filtered(self):
        out = eval_a.type_agreement(self.index, self.classes, angle_vectors([0]), ["top"], ks=(2,))
        self.assertEqual(out[2], 1.0)


class PerturbTest(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.image = Image.fromarray(rng.integers(0, 255, size=(100, 80, 3), dtype=np.uint8))

    def test_deterministic_per_seed(self):
        a = eval_a.perturb(self.image, 3)
        b = eval_a.perturb(self.image, 3)
        self.assertEqual(a.size, b.size)
        self.assertTrue(np.array_equal(np.asarray(a), np.asarray(b)))

    def test_different_seed_differs(self):
        a = np.asarray(eval_a.perturb(self.image, 3))
        b = np.asarray(eval_a.perturb(self.image, 4))
        self.assertFalse(a.shape == b.shape and np.array_equal(a, b))

    def test_result_is_rgb_and_a_crop_of_80_to_95_percent(self):
        for seed in range(20):
            out = eval_a.perturb(self.image.convert("L"), seed)
            self.assertEqual(out.mode, "RGB")
            self.assertGreaterEqual(out.width, math.floor(0.8 * 80))
            self.assertLessEqual(out.width, math.ceil(0.95 * 80))
            self.assertGreaterEqual(out.height, math.floor(0.8 * 100))
            self.assertLessEqual(out.height, math.ceil(0.95 * 100))

    def test_input_is_not_modified(self):
        before = np.asarray(self.image).copy()
        eval_a.perturb(self.image, 0)
        self.assertTrue(np.array_equal(before, np.asarray(self.image)))


class MeanColourEmbedder:
    name = "meancolour"

    def embed(self, images):
        vectors = np.stack([np.asarray(im.convert("RGB"), dtype=np.float32).mean(axis=(0, 1)) + 1e-3 for im in images])
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)


COLOURS = [(200, 0, 0), (200, 0, 0), (0, 200, 0), (0, 0, 200), (0, 200, 0)]
TYPES = ["shirt", "shirt", "pants", "pants", "shirt"]
NAMES = ["red", "red", "green", "blue", "green"]


class PerturbationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rows = []
        for i, colour in enumerate(COLOURS):
            path = Path(self.tmp.name) / f"{i}.png"
            Image.new("RGB", (40, 50), colour).save(path)
            self.rows.append({"id": 100 + i, "path": path, "article_type": TYPES[i], "our_class": None,
                              "colour": NAMES[i], "gender": None})
        self.embedder = MeanColourEmbedder()
        self.index = make_index(self.embedder.embed([Image.open(r["path"]).convert("RGB") for r in self.rows]))
        eval_a.perturb = lambda image, seed: image
        self.addCleanup(setattr, eval_a, "perturb", REAL_PERTURB)

    def test_item_is_excluded_and_near_duplicates_do_not_make_it_trivial(self):
        out = eval_a.perturbation_test(self.embedder, self.rows, self.index, ks=(1,))
        self.assertEqual(out["n"], 5)
        # rows 0 and 1 are identical: each finds the other. Row 3 has only ties at zero, so lower rows win.
        self.assertAlmostEqual(out["type"][1], 0.4)
        self.assertAlmostEqual(out["colour"][1], 0.8)

    def test_own_row_never_in_neighbours(self):
        # every item's own vector is its nearest neighbour and no other row shares its type or colour,
        # so the shares are 0.0 only when the item's own row is dropped (they would be 1.0 if it were kept)
        rows = []
        for i, (colour, kind, name) in enumerate(
            [((200, 0, 0), "shirt", "red"), ((0, 200, 0), "pants", "green"), ((0, 0, 200), "coat", "blue")]
        ):
            path = Path(self.tmp.name) / f"distinct{i}.png"
            Image.new("RGB", (40, 50), colour).save(path)
            rows.append({"id": 900 + i, "path": path, "article_type": kind, "our_class": None,
                         "colour": name, "gender": None})
        index = make_index(self.embedder.embed([Image.open(r["path"]).convert("RGB") for r in rows]))
        out = eval_a.perturbation_test(self.embedder, rows, index, ks=(1, 2))
        self.assertEqual(out["n"], 3)
        self.assertEqual(out["type"], {1: 0.0, 2: 0.0})
        self.assertEqual(out["colour"], {1: 0.0, 2: 0.0})

    def test_rows_without_type_or_colour_are_not_sampled(self):
        rows = [dict(r) for r in self.rows]
        rows[2]["article_type"] = None
        rows[3]["colour"] = None
        out = eval_a.perturbation_test(self.embedder, rows, self.index, ks=(1,))
        self.assertEqual(out["n"], 3)

    def test_n_limits_the_sample_and_is_deterministic(self):
        a = eval_a.perturbation_test(self.embedder, self.rows, self.index, n=3, seed=7, ks=(1, 2))
        b = eval_a.perturbation_test(self.embedder, self.rows, self.index, n=3, seed=7, ks=(1, 2))
        self.assertEqual(a["n"], 3)
        self.assertEqual(a, b)

    def test_runs_with_the_real_perturb(self):
        eval_a.perturb = REAL_PERTURB
        out = eval_a.perturbation_test(self.embedder, self.rows, self.index, ks=(1,))
        self.assertEqual(out["n"], 5)

if __name__ == "__main__":
    unittest.main()
