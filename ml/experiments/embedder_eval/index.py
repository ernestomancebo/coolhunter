"""Exact FAISS inner-product index over unit-norm embeddings, with a disk cache and subset search."""

import hashlib
import json
import os
from pathlib import Path

# faiss-cpu and torch each bundle libomp on macOS arm64, and loading both aborts the process.
# KMP_DUPLICATE_LIB_OK is unsupported by Intel; we accept that known risk and mitigate it by running
# FAISS single-threaded. The NumPy-oracle tests cover search correctness (with torch loaded too, since
# torch is imported first), and a subprocess test checks that both libraries coexist.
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


PROGRESS_EVERY = 20  # batches between progress lines


def ids_digest(ids):
    """First 8 hex chars of the sha1 of the id list; names the cache files of one row selection."""
    return hashlib.sha1(json.dumps(ids).encode()).hexdigest()[:8]


def _embed_rows(embedder, rows, batch_size, verbose=False):
    chunks = []
    for number, start in enumerate(range(0, len(rows), batch_size), 1):
        images = []
        for row in rows[start : start + batch_size]:
            try:
                with Image.open(row["path"]) as image:
                    image.draft(
                        "RGB", (448, 448)
                    )  # JPEG only: decode at reduced size, every model resizes to 224
                    image.load()
                    images.append(image.copy())
            except Exception as error:
                raise ValueError(
                    f"cannot read image for row id {row['id']}: {row['path']}"
                ) from error
        chunks.append(embedder.embed(images))
        if verbose and number % PROGRESS_EVERY == 0:
            print(
                f"{embedder.name}: {min(start + batch_size, len(rows))}/{len(rows)} images",
                flush=True,
            )
    return np.vstack(chunks)


def _load_cached(index_path, ids_path, ids):
    """The cached index if it matches the ids exactly and holds one vector per id, else None."""
    if not (index_path.exists() and ids_path.exists()):
        return None
    try:
        if json.loads(ids_path.read_text()) != ids:
            return None
        index = faiss.read_index(str(index_path))
    except json.JSONDecodeError, RuntimeError:
        return None
    return index if index.ntotal == len(ids) else None


def build_index(embedder, rows, cache_dir, batch_size=64, verbose=False):
    """Embed every row in order and return an IndexFlatIP; reuse the cache only if the row ids match.

    Cache files are named by model, row count and id digest, so indexes of different selections coexist.
    """
    if not rows:
        raise ValueError("rows is empty")
    cache_dir = Path(cache_dir)
    ids = [row["id"] for row in rows]
    stem = f"{embedder.name}-{len(ids)}-{ids_digest(ids)}"
    index_path = cache_dir / f"{stem}.faiss"
    ids_path = cache_dir / f"{stem}.ids.json"
    cached = _load_cached(index_path, ids_path, ids)
    if cached is not None:
        return cached
    vectors = _embed_rows(embedder, rows, batch_size, verbose)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    cache_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_path))
    ids_path.write_text(json.dumps(ids))
    return index


def rows_by_class(classes):
    """{class: [row positions]} from one class per row, in row order; rows whose class is None are skipped.

    The lists are the `subset` argument of `search`.
    """
    positions = {}
    for position, name in enumerate(classes):
        if name is not None:
            positions.setdefault(name, []).append(position)
    return positions


def search(index, queries, k, subset=None):
    """Return (indices, scores) of shape (n_queries, k); -1 and -inf pad missing results.

    Rows are ordered by score descending, ties by the lower row number.
    """
    queries = np.ascontiguousarray(queries, dtype=np.float32)
    n = len(queries)
    if subset is None:
        scores, indices = index.search(queries, k)
    elif len(subset) == 0:
        return np.full((n, k), -1, dtype=np.int64), np.full(
            (n, k), -np.inf, dtype=np.float32
        )
    else:
        ids = np.unique(np.asarray(subset, dtype=np.int64))
        params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(ids))
        scores, indices = index.search(queries, k, params=params)
    indices = indices.astype(np.int64)
    scores = np.where(indices < 0, -np.inf, scores).astype(np.float32)
    for row in range(n):
        order = np.lexsort(
            (
                np.where(indices[row] < 0, np.iinfo(np.int64).max, indices[row]),
                -scores[row],
            )
        )
        indices[row] = indices[row][order]
        scores[row] = scores[row][order]
    return indices, scores
