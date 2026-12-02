# People tags, single-photo matching chain, retrieval metrics

Beads: coolhunter-vision-ov0 (embedder evaluation), -tgf (chain), -2rz (metrics).
Spec context: `docs/superpowers/specs/2026-12-02-embedder-eval-design.md`, `ml/README.md`.
This is similarity search over a catalog. There is no RAG or LLM generation anywhere in it.

## Global constraints

- Code under `ml/experiments/`, tests under `tests/` (unittest style like the existing `tests/test_embedder_*.py`).
  Test files import the package modules the same way the existing ones do (check `tests/test_embedder_run.py`).
- No new dependencies. torch must be imported before faiss (see `index.py`).
- Do not commit anything under `ml/datasets/`, `runs/`, or any image. Do not touch or stage `.beads/metadata.json`,
  `.env.example`, `pyproject.toml`, `uv.lock`.
- Commit directly on master with explicit pathspecs only (`git add <files>`; never `-A`/`.`). Commit messages are plain,
  imperative, one subject line plus an optional short body. NO Co-Authored-By line, NO session id or link, NO mention of
  Claude, AI, agents or automation. Pre-commit hooks run; if they fail, fix and re-commit, never `--no-verify`.
- Run `uv run --locked ruff check` and the full suite (`uv run --locked python -m unittest discover -s tests`, or the
  repo's `just` test recipe) before every commit. Report any failing test by name.
- TDD: write the failing test, watch it fail, then implement.

## Task 1: people tags for the OCEANS snaps

Create `ml/experiments/oceans_snaps/people.py` and `tests/test_oceans_people.py`.

Purpose: record, per snap, how many people are in `images/<id>/main.jpg`, so evaluations can run on `single` and `multi`
separately.

- `PROMINENT = 0.5`: a person is prominent when their box height is at least this share of the photo height.
- `classify(boxes, height) -> dict`: `boxes` is a list of `{"conf": float, "xyxy": [x1, y1, x2, y2]}` in pixels.
  Returns `{"people": len(boxes), "prominent": n, "subset": "single" | "multi" | "none"}`;
  `single` = exactly one prominent person, `multi` = two or more, `none` = zero.
- `detect(model, path, conf=0.3) -> (boxes, height)` using an ultralytics model with `classes=[0]`.
- `tag(images_dir, out_path, model, conf=0.3)` writes `people.jsonl`, one line per snap id (sorted by id):
  `{"id", "people", "prominent", "subset", "boxes": [{"conf", "xyxy"}]}`. Re-running rewrites the whole file.
- CLI: `python ml/experiments/oceans_snaps/people.py --images ml/datasets/oceans-snaps/images --out
  ml/datasets/oceans-snaps/people.jsonl [--weights yolo11n.pt]`, plus a Justfile recipe `oceans-people`
  (same style as `oceans-snaps`).
- Tests use a fake model (no download). Cover: single, multi (two prominent), small background people do not count,
  zero people, box exactly at the 0.5 threshold counts as prominent.
- Also fix `ml/datasets/oceans-snaps/README.md`: replace "Single person only" claims with the truth (about a quarter of
  the first 30 snaps show two prominent people; `people.jsonl` tags each snap `single`/`multi`). The README is the one
  file under `ml/datasets/` that IS tracked: commit it with this task.

Commit: "Tag OCEANS snaps as single or multi person".

## Task 2: retrieval metrics (Recall@K, mAP@K, NDCG@K)

Create `ml/experiments/embedder_eval/retrieval_metrics.py` and `tests/test_embedder_retrieval_metrics.py`.

Pure NumPy functions over one ranked list and a set of relevant ids:

- `recall_at_k(ranked, relevant, k) -> float`: share of `relevant` found in `ranked[:k]`; `None` when `relevant` is empty.
- `hit_at_k(ranked, relevant, k) -> float`: 1.0 if any relevant item is in the top k, else 0.0.
- `average_precision_at_k(ranked, relevant, k) -> float | None`: sum of precision@i at each relevant hit i <= k divided
  by `min(len(relevant), k)`.
- `ndcg_at_k(ranked, relevant, k) -> float | None`: binary gains, log2(i+1) discount, ideal DCG over
  `min(len(relevant), k)`.
- `summarise(rankings, relevants, ks=(1, 5, 10)) -> dict`: `{k: {"recall": mean, "hit": mean, "map": mean, "ndcg": mean}}`
  skipping queries whose `relevant` is empty (report `queries` used).
- Hand-computed expected values in the tests (perfect ranking, miss, one hit at rank 3, k larger than the list,
  duplicates in `ranked` counted once, empty relevant gives None).

Then `perturbation_retrieval(embedder, rows, index, n=500, seed=0, ks=(1, 5, 10))` in the same module, reusing
`eval_a.perturb` and the same sampling as `eval_a.perturbation_test`:

- Query = perturbed catalog image; unlike `perturbation_test`, the query's own row is KEPT in the ranking.
- Two relevance definitions, reported side by side:
  - `exact`: relevant = `{own row}` (product identity; pessimistic because Myntra has near-duplicate products).
  - `style`: relevant = every OTHER row with the same `article_type` and `colour` (own row excluded from both ranking and
    relevant set for this one).
- Search is class-filtered like production: subset = rows of the query's `our_class` (skip queries with no class).
- Returns `{"exact": summarise(...), "style": summarise(...)}`. Test with a tiny fake embedder and a flat index built
  from synthetic vectors (no model download).
- Wire it into `run.py` subcommand `a` and its markdown report as a new section "Retrieval (perturbed catalog images)"
  next to the existing tables; keep the existing sections unchanged.

Commit: "Add Recall@K, mAP@K and NDCG@K retrieval metrics".

## Task 3: single-photo matching chain

Create `ml/experiments/embedder_eval/pipeline.py` and `tests/test_embedder_pipeline.py`.

- `class Matcher(segmenter, embedder, index, rows, style="masked")` with
  `match(photo_path, k=5) -> {"photo": str, "garments": [...]}`.
  Each garment: `{"class", "score", "box": [x1, y1, x2, y2], "items": [{"id", "path", "score", "article_type",
  "colour"}]}`, items ranked by cosine score, class-filtered (subset = catalog rows of that class).
  One garment per class per photo (reuse `queries.segmenter_queries` and `run.best_per_slot` semantics: highest
  confidence). A garment whose crop is unusable (`queries.crop` returns None) or whose class has no catalog rows is
  returned with `items: []` and a `"note"` string, never dropped silently.
- `Matcher.from_paths(segmenter_path, embedder_name, cache_dir, catalog_root, device="mps", style="masked")`
  loads everything (catalog via `catalog.cached_catalog`, index via `index.build_index`).
- CLI subcommand `match` in `run.py`: `--photo PATH --k 5 --models fashionclip` (single embedder) printing the result as
  JSON, plus Justfile recipe `embedder-match`. Existing subcommands unchanged.
- Tests: fake segmenter (returns masks), fake embedder, flat index over synthetic vectors; check class filtering,
  ranking order, the empty-class and unusable-crop notes, and that `match` calls the model once per photo.
- Refactor `run_sheets` to use the Matcher only if it stays simple; otherwise leave it and say so in the report.

Commit: "Add single-photo matching chain".

## Report

Write the full report to the path the controller gives you; return only status, commit hashes, one-line test summary,
and concerns.
