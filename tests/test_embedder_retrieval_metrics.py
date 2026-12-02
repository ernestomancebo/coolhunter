"""Recall@K, hit@K, mAP@K and NDCG@K over one ranked list, their summary, and the perturbed-catalog retrieval run."""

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
import retrieval_metrics as rm

REAL_PERTURB = eval_a.perturb
IDCG_TWO = 1 + 1 / math.log2(3)


class MetricTest(unittest.TestCase):
    def test_perfect_ranking(self):
        ranked, relevant = [1, 2, 3, 4], {1, 2, 3}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 3), 1.0)
        self.assertEqual(rm.hit_at_k(ranked, relevant, 3), 1.0)
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 3), 1.0)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 3), 1.0)

    def test_miss(self):
        ranked, relevant = [4, 5, 6], {1}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 3), 0.0)
        self.assertEqual(rm.hit_at_k(ranked, relevant, 3), 0.0)
        self.assertEqual(rm.average_precision_at_k(ranked, relevant, 3), 0.0)
        self.assertEqual(rm.ndcg_at_k(ranked, relevant, 3), 0.0)

    def test_one_hit_at_rank_three(self):
        ranked, relevant = [9, 8, 1, 7], {1}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 5), 1.0)
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 5), 1 / 3)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 5), 0.5)  # (1/log2(4)) / (1/log2(2))
        self.assertEqual(rm.recall_at_k(ranked, relevant, 2), 0.0)
        self.assertEqual(rm.hit_at_k(ranked, relevant, 2), 0.0)
        self.assertEqual(rm.ndcg_at_k(ranked, relevant, 2), 0.0)

    def test_two_relevant_split_across_the_list(self):
        ranked, relevant = [1, 9, 2], {1, 2}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 3), 1.0)
        self.assertEqual(rm.recall_at_k(ranked, relevant, 2), 0.5)
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 3), (1 + 2 / 3) / 2)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 3), (1 + 0.5) / IDCG_TWO)

    def test_k_below_relevant_count_uses_k_as_the_divisor(self):
        ranked, relevant = [1, 2, 3], {1, 2, 3}
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 2), 1.0)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 2), 1.0)
        self.assertAlmostEqual(rm.recall_at_k(ranked, relevant, 2), 2 / 3)

    def test_k_larger_than_the_list(self):
        ranked, relevant = [1], {1, 2}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 10), 0.5)
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 10), 0.5)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 10), 1 / IDCG_TWO)

    def test_duplicates_in_ranked_count_once(self):
        ranked, relevant = [1, 1, 2], {1, 2}
        self.assertEqual(rm.recall_at_k(ranked, relevant, 2), 1.0)
        self.assertAlmostEqual(rm.average_precision_at_k(ranked, relevant, 2), 1.0)
        self.assertAlmostEqual(rm.ndcg_at_k(ranked, relevant, 2), 1.0)

    def test_empty_relevant_gives_none_except_hit(self):
        self.assertIsNone(rm.recall_at_k([1, 2], set(), 2))
        self.assertIsNone(rm.average_precision_at_k([1, 2], set(), 2))
        self.assertIsNone(rm.ndcg_at_k([1, 2], set(), 2))
        self.assertEqual(rm.hit_at_k([1, 2], set(), 2), 0.0)


class SummariseTest(unittest.TestCase):
    def test_means_over_queries_with_relevant_items(self):
        rankings = [[1, 2, 3], [9, 8, 1], [5, 6]]
        relevants = [{1}, {1}, set()]
        out = rm.summarise(rankings, relevants, ks=(1, 3))
        self.assertEqual(out[1]["queries"], 2)
        self.assertAlmostEqual(out[1]["recall"], 0.5)
        self.assertAlmostEqual(out[1]["hit"], 0.5)
        self.assertAlmostEqual(out[1]["map"], 0.5)
        self.assertAlmostEqual(out[1]["ndcg"], 0.5)
        self.assertAlmostEqual(out[3]["recall"], 1.0)
        self.assertAlmostEqual(out[3]["map"], (1 + 1 / 3) / 2)
        self.assertAlmostEqual(out[3]["ndcg"], (1 + 0.5) / 2)

    def test_no_usable_queries(self):
        out = rm.summarise([[1]], [set()], ks=(1,))
        self.assertEqual(out[1], {"recall": None, "hit": None, "map": None, "ndcg": None, "queries": 0})


class MeanColourEmbedder:
    name = "meancolour"

    def embed(self, images):
        vectors = np.stack([np.asarray(im.convert("RGB"), dtype=np.float32).mean(axis=(0, 1)) + 1e-3 for im in images])
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)


RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)
# id, colour, article_type, class, colour name. Rows 0 and 1 are identical; row 5 has no class.
SPECS = [
    (100, RED, "Shirts", "top", "red"),
    (101, RED, "Shirts", "top", "red"),
    (102, GREEN, "Trousers", "pants", "green"),
    (103, BLUE, "Trousers", "pants", "blue"),
    (104, GREEN, "Shirts", "top", "green"),
    (105, RED, "Watches", None, "red"),
]


class PerturbationRetrievalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rows = []
        for i, (pid, colour, kind, our_class, name) in enumerate(SPECS):
            path = Path(self.tmp.name) / f"{i}.png"
            Image.new("RGB", (40, 50), colour).save(path)
            self.rows.append({"id": pid, "path": path, "article_type": kind, "our_class": our_class,
                              "colour": name, "gender": None})
        self.embedder = MeanColourEmbedder()
        vectors = self.embedder.embed([Image.open(r["path"]).convert("RGB") for r in self.rows])
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(np.ascontiguousarray(vectors))
        eval_a.perturb = lambda image, seed: image
        self.addCleanup(setattr, eval_a, "perturb", REAL_PERTURB)

    def test_exact_keeps_own_row_and_skips_rows_without_a_class(self):
        out = rm.perturbation_retrieval(self.embedder, self.rows, self.index, ks=(1, 2))
        exact = out["exact"]
        self.assertEqual(exact[1]["queries"], 5)  # the watch has no class
        # the twin rows tie, the lower row wins: row 1 misses at 1 and finds itself at 2, the other four hit at 1
        self.assertAlmostEqual(exact[1]["hit"], 0.8)
        self.assertAlmostEqual(exact[1]["recall"], 0.8)
        self.assertAlmostEqual(exact[1]["map"], 0.8)
        self.assertAlmostEqual(exact[1]["ndcg"], 0.8)
        self.assertAlmostEqual(exact[2]["hit"], 1.0)

    def test_style_excludes_own_row_and_needs_relevant_rows(self):
        out = rm.perturbation_retrieval(self.embedder, self.rows, self.index, ks=(1, 2))
        style = out["style"]
        # only rows 0 and 1 share type and colour with another row; the watch is outside the class subset
        self.assertEqual(style[1]["queries"], 2)
        for key in ("recall", "hit", "map", "ndcg"):
            self.assertAlmostEqual(style[1][key], 1.0)

    def test_search_is_class_filtered(self):
        # green trousers and a green shirt look identical, so unfiltered the lower row would win both queries
        rows = [self.rows[2], self.rows[4]]
        vectors = self.embedder.embed([Image.open(r["path"]).convert("RGB") for r in rows])
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(np.ascontiguousarray(vectors))
        out = rm.perturbation_retrieval(self.embedder, rows, index, ks=(1,))
        self.assertEqual(out["exact"][1]["queries"], 2)
        self.assertAlmostEqual(out["exact"][1]["hit"], 1.0)

    def test_n_limits_the_sample_and_is_deterministic(self):
        a = rm.perturbation_retrieval(self.embedder, self.rows, self.index, n=3, seed=7, ks=(1,))
        b = rm.perturbation_retrieval(self.embedder, self.rows, self.index, n=3, seed=7, ks=(1,))
        self.assertEqual(a, b)
        self.assertLessEqual(a["exact"][1]["queries"], 3)


if __name__ == "__main__":
    unittest.main()
