"""Exact FAISS inner-product index over unit-norm embeddings, with a disk cache and subset search."""

import json
import os
from pathlib import Path

# faiss-cpu and torch each bundle libomp on macOS arm64, and loading both aborts the process.
# This setting is unsupported by Intel; we accept that known risk and mitigate it by running FAISS
# single-threaded. The NumPy-oracle tests cover search correctness but run without torch.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

# Loading faiss before torch makes the torch ViT initialisation crash on macOS arm64.
# isort: off
import torch  # noqa: F401
import faiss
# isort: on
import numpy as np
from PIL import Image

# Avoid two OpenMP runtimes contending; a flat search of this size is fast single-threaded.
faiss.omp_set_num_threads(1)


def _embed_rows(embedder, rows, batch_size):
    chunks = []
    for start in range(0, len(rows), batch_size):
        images = []
        for row in rows[start : start + batch_size]:
            try:
                with Image.open(row["path"]) as image:
                    image.load()
                    images.append(image.copy())
            except Exception as error:
                raise ValueError(f"cannot read image for row id {row['id']}: {row['path']}") from error
        chunks.append(embedder.embed(images))
    return np.vstack(chunks)


def build_index(embedder, rows, cache_dir, batch_size=64):
    """Embed every row in order and return an IndexFlatIP; reuse the cache only if the row ids match."""
    if not rows:
        raise ValueError("rows is empty")
    cache_dir = Path(cache_dir)
    index_path = cache_dir / f"{embedder.name}.faiss"
    ids_path = cache_dir / f"{embedder.name}.ids.json"
    ids = [row["id"] for row in rows]
    if index_path.exists() and ids_path.exists() and json.loads(ids_path.read_text()) == ids:
        return faiss.read_index(str(index_path))
    vectors = _embed_rows(embedder, rows, batch_size)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    cache_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_path))
    ids_path.write_text(json.dumps(ids))
    return index


def search(index, queries, k, subset=None):
    """Return (indices, scores) of shape (n_queries, k); -1 and -inf pad missing results.

    Rows are ordered by score descending, ties by the lower row number.
    """
    queries = np.ascontiguousarray(queries, dtype=np.float32)
    n = len(queries)
    if subset is None:
        scores, indices = index.search(queries, k)
    elif len(subset) == 0:
        return np.full((n, k), -1, dtype=np.int64), np.full((n, k), -np.inf, dtype=np.float32)
    else:
        ids = np.unique(np.asarray(subset, dtype=np.int64))
        params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(ids))
        scores, indices = index.search(queries, k, params=params)
    indices = indices.astype(np.int64)
    scores = np.where(indices < 0, -np.inf, scores).astype(np.float32)
    for row in range(n):
        order = np.lexsort((np.where(indices[row] < 0, np.iinfo(np.int64).max, indices[row]), -scores[row]))
        indices[row] = indices[row][order]
        scores[row] = scores[row][order]
    return indices, scores
