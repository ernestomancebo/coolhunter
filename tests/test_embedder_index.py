"""The FAISS index must agree with a plain NumPy search and its cache must follow the row ids."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import index as idx


def unit(n, d, seed=0):
    v = np.random.default_rng(seed).normal(size=(n, d)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def numpy_search(vectors, queries, k, subset=None):
    n = len(vectors)
    allowed = (
        np.arange(n)
        if subset is None
        else np.unique(np.asarray(subset, dtype=np.int64))
    )
    out_i = np.full((len(queries), k), -1, dtype=np.int64)
    out_s = np.full((len(queries), k), -np.inf, dtype=np.float32)
    for q, query in enumerate(queries):
        scores = vectors[allowed] @ query
        order = np.lexsort((allowed, -scores))[:k]
        out_i[q, : len(order)] = allowed[order]
        out_s[q, : len(order)] = scores[order]
    return out_i, out_s


def make_index(vectors):
    import faiss

    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return index


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.vectors = unit(50, 16)
        self.queries = unit(5, 16, seed=1)
        self.index = make_index(self.vectors)

    def check(self, k, subset=None):
        got_i, got_s = idx.search(self.index, self.queries, k, subset)
        want_i, want_s = numpy_search(self.vectors, self.queries, k, subset)
        self.assertEqual(got_i.shape, (5, k))
        np.testing.assert_array_equal(got_i, want_i)
        np.testing.assert_allclose(got_s, want_s, atol=1e-5)

    def test_matches_oracle(self):
        self.check(10)

    def test_matches_oracle_with_subset(self):
        self.check(7, np.array([3, 4, 9, 20, 21, 33, 40, 41, 49]))

    def test_ties_break_by_lower_index(self):
        vectors = np.vstack([self.vectors[:1]] * 4 + [self.vectors[1:10]])
        index = make_index(vectors)
        got_i, _ = idx.search(index, vectors[:1], 4)
        np.testing.assert_array_equal(got_i[0], [0, 1, 2, 3])

    def test_pads_when_k_exceeds_candidates(self):
        got_i, got_s = idx.search(self.index, self.queries, 5, np.array([2, 7]))
        np.testing.assert_array_equal(got_i[:, 2:], -1)
        self.assertTrue(np.all(np.isneginf(got_s[:, 2:])))
        self.assertTrue(np.all(got_i[:, :2] >= 0))

    def test_empty_subset_returns_nothing(self):
        got_i, got_s = idx.search(
            self.index, self.queries, 3, np.array([], dtype=np.int64)
        )
        np.testing.assert_array_equal(got_i, -1)
        self.assertTrue(np.all(np.isneginf(got_s)))


class RowsByClassTest(unittest.TestCase):
    def test_groups_row_positions_and_skips_none(self):
        classes = ["top", None, "pants", "top", None, "top"]
        self.assertEqual(idx.rows_by_class(classes), {"top": [0, 3, 5], "pants": [2]})

    def test_empty_and_all_none(self):
        self.assertEqual(idx.rows_by_class([]), {})
        self.assertEqual(idx.rows_by_class([None, None]), {})


class FakeEmbedder:
    name = "fake"

    def __init__(self):
        self.calls = []

    def embed(self, images):
        self.calls.append(len(images))
        return np.stack(
            [
                np.array([im.getpixel((0, 0))[0], 1.0, 0.0], dtype=np.float32)
                for im in images
            ]
        )


class BuildIndexTest(unittest.TestCase):
    def rows(self, root, ids):
        rows = []
        for i in ids:
            path = root / f"{i}.png"
            Image.new("RGB", (4, 4), (i, 0, 0)).save(path)
            rows.append({"id": i, "path": path})
        return rows

    def test_cache_reused_and_rebuilt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            emb = FakeEmbedder()
            rows = self.rows(root, [1, 2, 3])
            index = idx.build_index(emb, rows, cache, batch_size=2)
            self.assertEqual(index.ntotal, 3)
            self.assertEqual(emb.calls, [2, 1])
            files = sorted(path.name for path in cache.iterdir())
            self.assertEqual(
                files,
                [
                    f"fake-3-{idx.ids_digest([1, 2, 3])}.faiss",
                    f"fake-3-{idx.ids_digest([1, 2, 3])}.ids.json",
                ],
            )
            again = idx.build_index(emb, rows, cache, batch_size=2)
            self.assertEqual(again.ntotal, 3)
            self.assertEqual(emb.calls, [2, 1])
            idx.build_index(emb, rows[:2], cache, batch_size=2)
            self.assertEqual(emb.calls, [2, 1, 2])
            idx.build_index(emb, list(reversed(rows[:2])), cache, batch_size=2)
            self.assertEqual(emb.calls, [2, 1, 2, 2])

    def test_different_subsets_live_side_by_side(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            emb = FakeEmbedder()
            rows = self.rows(root, [1, 2, 3])
            idx.build_index(emb, rows, cache, batch_size=8)
            idx.build_index(emb, rows[:2], cache, batch_size=8)
            self.assertEqual(emb.calls, [3, 2])
            idx.build_index(emb, rows, cache, batch_size=8)
            idx.build_index(emb, rows[:2], cache, batch_size=8)
            self.assertEqual(emb.calls, [3, 2])
            self.assertEqual(len(list(cache.glob("*.faiss"))), 2)

    def test_index_with_wrong_row_count_is_rebuilt(self):
        import faiss

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            emb = FakeEmbedder()
            rows = self.rows(root, [1, 2, 3])
            idx.build_index(emb, rows, cache, batch_size=8)
            (faiss_path,) = cache.glob("*.faiss")
            short = faiss.IndexFlatIP(3)
            short.add(np.ones((2, 3), dtype=np.float32))
            faiss.write_index(short, str(faiss_path))
            self.assertEqual(idx.build_index(emb, rows, cache, batch_size=8).ntotal, 3)
            self.assertEqual(emb.calls, [3, 3])

    def test_corrupt_ids_file_is_rebuilt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            emb = FakeEmbedder()
            rows = self.rows(root, [1, 2, 3])
            idx.build_index(emb, rows, cache, batch_size=8)
            (ids_path,) = cache.glob("*.ids.json")
            ids_path.write_text("[1, 2")
            self.assertEqual(idx.build_index(emb, rows, cache, batch_size=8).ntotal, 3)
            self.assertEqual(emb.calls, [3, 3])

    def test_verbose_reports_progress_and_default_is_silent(self):
        import contextlib
        import io

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = self.rows(root, list(range(1, 6)))
            quiet = io.StringIO()
            with contextlib.redirect_stdout(quiet):
                idx.build_index(FakeEmbedder(), rows, root / "a", batch_size=1)
            self.assertEqual(quiet.getvalue(), "")
            loud = io.StringIO()
            with contextlib.redirect_stdout(loud):
                idx.build_index(
                    FakeEmbedder(), rows, root / "b", batch_size=1, verbose=True
                )
            self.assertEqual(loud.getvalue(), "")  # 5 batches: fewer than 20
            many = self.rows(root, list(range(10, 50)))
            with contextlib.redirect_stdout(loud):
                idx.build_index(
                    FakeEmbedder(), many, root / "c", batch_size=1, verbose=True
                )
            self.assertIn("fake: 20/40 images", loud.getvalue())
            self.assertIn("fake: 40/40 images", loud.getvalue())

    def test_jpeg_and_png_both_build(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (900, 600), (200, 0, 0)).save(root / "a.jpg")
            Image.new("RGB", (30, 30), (100, 0, 0)).save(root / "b.png")
            rows = [
                {"id": 1, "path": root / "a.jpg"},
                {"id": 2, "path": root / "b.png"},
            ]
            index = idx.build_index(FakeEmbedder(), rows, root / "c")
            self.assertEqual(index.ntotal, 2)

    def test_empty_rows_rejected(self):
        with TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            idx.build_index(FakeEmbedder(), [], Path(tmp))

    def test_unreadable_image_names_row_id(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = self.rows(root, [1])
            bad = root / "bad.png"
            bad.write_bytes(b"nope")
            rows.append({"id": 77, "path": bad})
            with self.assertRaisesRegex(ValueError, "77"):
                idx.build_index(FakeEmbedder(), rows, root / "c")


CHILD = """
import sys
import torch
sys.path.insert(0, {folder!r})
import index
import numpy as np
import faiss

v = np.random.default_rng(0).normal(size=(20, 8)).astype(np.float32)
v /= np.linalg.norm(v, axis=1, keepdims=True)
flat = faiss.IndexFlatIP(8)
flat.add(v)
index.search(flat, v[:3], 4)
x = torch.ones(64, 64)
assert (x @ x).sum().item() == 64 * 64 * 64
print("ok")
"""


class SharedProcessTest(unittest.TestCase):
    def test_torch_and_faiss_can_share_one_process(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if key != "KMP_DUPLICATE_LIB_OK"
        }
        folder = str(Path(__file__).parents[1] / "ml/experiments/embedder_eval")
        result = subprocess.run(
            [sys.executable, "-c", CHILD.format(folder=folder)],
            check=False,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


TIMM_CHILD = """
import sys
sys.path.insert(0, {folder!r})
import index
import timm

timm.create_model("vit_tiny_patch16_224", pretrained=False, num_classes=0)
print("ok")
"""


class ImportOrderTest(unittest.TestCase):
    def test_a_timm_model_can_be_created_after_importing_index(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if key != "KMP_DUPLICATE_LIB_OK"
        }
        folder = str(Path(__file__).parents[1] / "ml/experiments/embedder_eval")
        result = subprocess.run(
            [sys.executable, "-c", TIMM_CHILD.format(folder=folder)],
            check=False,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
