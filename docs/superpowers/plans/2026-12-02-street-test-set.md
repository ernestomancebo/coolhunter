# Street test set, local judging page and street scoring

Bead: coolhunter-vision-2rz. Spec: `docs/superpowers/specs/2026-12-02-street-test-set-design.md` (read it first; it is
binding, this plan only fixes interfaces and file formats). Similarity search only; no generation step.

## Global constraints

- Code in `ml/experiments/embedder_eval/`, tests in `tests/` (unittest, shared fakes in `tests/embedder_fakes.py`;
  run with `uv run --locked python -m unittest discover -s tests`). No new dependencies: the judging server uses the
  standard library only.
- torch is imported before faiss (see `index.py`). Reuse `queries.crop`, `queries.best_per_slot`,
  `queries.segmenter_queries`, `index.build_index/search/rows_by_class`, `retrieval_metrics.summarise`,
  `catalog.cached_catalog`, `judging.py` helpers. Do not copy logic that exists.
- Data lives under `ml/datasets/embedder-eval-street/` (gitignored, never committed): OCEANS photos are licence
  restricted and Myntra's licence is unverified, so no image is ever committed, uploaded or served beyond 127.0.0.1.
- Do not touch or stage `.beads/metadata.json`, `.env.example`, `pyproject.toml`, `uv.lock`. Do not run real models,
  downloads, the real catalog, or the embedder evaluation: a long evaluation is running on this machine. Tests use fakes.
- Commits on master, explicit pathspecs (`git add <files>`), plain imperative subject lines, NO Co-Authored-By, NO
  session id or link, NO mention of Claude/AI/agents/automation. Pre-commit hooks run; never `--no-verify`.
- Before each commit: `uv run --locked ruff check` and the full suite; report failing tests by name.
- TDD: watch each new test fail before implementing. Do not dispatch subagents.

## File formats (all under `ml/datasets/embedder-eval-street/`)

- `queries.json`: list of `{"garment_id": "<snap>-<class>", "snap": int, "split": "dev"|"test", "our_class": str,
  "label_english": str, "fine_types": [article_type, ...] | null, "crop": "crops/<garment_id>.jpg", "score": float}`.
- `segmenter-check.json`: `{class: {"labelled": n, "found": n, "recall": float|null, "unlisted_detections": n}}`
  per split.
- `pool.json`: `{"garments": [{"garment_id", "our_class", "crop", "candidates": [{"cid": "c0001", "image":
  "candidates/c0001.jpg"}]}]}`. Candidates are shuffled with a fixed seed; `cid`s are opaque. This is the ONLY file the
  judging page reads, and it carries no model name, rank or score.
- `key.json`: `{cid: {"row_id": <catalog row id>, "hits": {embedder: rank (1-based)}}}`; never sent to the page.
- `judgments.json`: `{garment_id: {cid: 0|1}}`, written by the judging server; a garment is "finished" when every
  candidate has a value.

## Task 1: split, fine types, queries, segmenter check

`street_set.py` + `tests/test_street_set.py`.

- `split(snap_ids) -> {id: "dev"|"test"}`: order ids by `sha1(str(id)).hexdigest()`; the first 25 are dev, the rest
  test (fewer than 25 ids: all dev). Pure, no seed.
- `FINE_TYPES`: dict English label -> list of Myntra article types, for the labels in the spec's level 1 list. Build it
  by checking `catalog.ARTICLE_TYPE_TO_CLASS` and only use types that exist there; labels without a confident
  catalog type stay out. `fine_types(label) -> list | None` (None for generic labels: shoes, pants, hat, bag, belt, glasses).
- `build_queries(snaps, people, segmenter, load_image, crop_style, out_dir) -> (queries, stats)`: for each `single` snap
  (`people.jsonl`) take `main.jpg`, run `segmenter_queries` + `best_per_slot`, keep a class only when the snap's mapped
  items list it and at least one such item is not ambiguous; classes outside our 8 street classes (footwear, pants, top,
  outer, headwear, sunglasses, bag, belt) are dropped; rejected crops are counted in `stats["skipped_crops"]`; write
  crop JPEGs to `crops/`. `label_english` is the first non-ambiguous item of that class.
- `segmenter_check(snaps, people, detections_by_snap) -> dict` in the format above (labelled non-ambiguous classes of
  single snaps vs detected classes, per split; `unlisted_detections` counts detected classes the snap does not list).
- Tests: split determinism and the 25/64 proportion on 89 ids, small input, fine-type lookup incl. None, class and
  ambiguity filtering, snaps missing from people.jsonl are an error, multi snaps excluded, skipped-crop counting,
  segmenter check numbers on a hand-made example.

Commit: "Build the street queries with a dev and test split".

## Task 2: pooling for hand judgment

Add to `street_set.py` (+ tests): `sample_garments(queries, n=40, seed=0)` (test split only, stratified by class, at
least 2 per class when the class has them, never more than available, deterministic) and
`build_pool(sample, embedders, indexes, rows, crop_loader, out_dir, top=5, seed=0)`: for each garment embed the crop
with each embedder, class-filtered search (`rows_by_class` subset), take each model's top `top`, union them, copy each
candidate catalog image into `candidates/<cid>.jpg` (one cid per distinct catalog row, reused across garments), shuffle
candidates per garment with `random.Random(seed)`, write `pool.json` and `key.json`. Tests with fake embedders: union
size, shared candidates get one cid, shuffle is deterministic, pool.json contains no embedder name/rank/score (assert on
the serialized text).

Commit: "Pool each embedder's top results for hand judgment".

## Task 3: local judging page (`judge.py`)

`ml/experiments/embedder_eval/judge.py` + `tests/test_judge.py`. Standard library only.

- A server bound to 127.0.0.1 only (never 0.0.0.0), default port 8765, serving files from the street directory:
  `GET /` the page, `GET /api/pool` -> pool.json, `GET /api/judgments` -> judgments.json (empty `{}` if absent),
  `POST /api/judge` with `{"garment_id","cid","value": 0|1|null}` updates one judgment (null clears) and writes
  `judgments.json` atomically (temp file + rename), `GET /crops/...` and `/candidates/...` images. Reject path
  traversal and any other path with 404; reject malformed POST bodies with 400 without changing the file.
- The page is a single static `judge.html` stored next to `judge.py` (no network, no CDN, no external fonts). UI:
  class filter chips with per-class progress (judged/total), a garment list with done/not done marks and "unfinished
  only" toggle, the street crop large on top, the candidate grid below; click or keys `1` (acceptable) / `0` (not) /
  arrow keys to move; `u` clears; visible counts of judged candidates; works after a reload because judgments come from
  the server. It must not display any model name, rank or score (it has none).
- CLI: `python judge.py --dir ml/datasets/embedder-eval-street [--port 8765]` prints the URL and opens nothing by itself;
  Justfile recipe `street-judge`.
- Tests: start the server on port 0 in a thread against a temp directory; check read/write round trip, atomic update
  of one cell without touching the others, null clears, bad body 400 and file unchanged, traversal 404, 127.0.0.1
  binding, and that `judge.html` contains no `http://`/`https://` URL.

Commit: "Add a local page for hand-judging street candidates".

## Task 4: street scoring and the commands

`street_score.py` + `tests/test_street_score.py`, then `run.py` subcommands and Justfile recipes.

- `score_fine_type(queries, rankings_by_embedder, rows)`: level 1; for test queries with `fine_types`, relevant = rows
  of the query's class whose `article_type` is in `fine_types`; `retrieval_metrics.summarise` per embedder and per class.
- `score_judged(judgments, key, rows_by_embedder_rankings)`: level 2; a garment's relevant set = candidates judged 1;
  rankings are each embedder's top-10 over the catalog (class-filtered), mapped to cids through `key.json`; unjudged
  catalog rows are not relevant; garments with no relevant candidate are listed, not averaged; unfinished garments
  are an error naming them.
- Report `results/street.md` (+ `.json`) with level 1 and level 2 side by side per embedder and per class, dev and test
  separately, query counts at every level, and the segmenter check table. Never merge the levels.
- `run.py` subcommands: `street-build` (queries + segmenter check + sample + pool; `--crop-style masked|rect`,
  `--models`, `--segmenter`, `--sample 40`, `--seed 0`), `street-score`. Justfile recipes `street-build`,
  `street-score` (and `street-judge` from task 3). Existing subcommands unchanged. README section describing the flow.
- Tests with fakes: level 1 numbers by hand, level 2 numbers by hand, unfinished garments error, no-relevant garments
  listed, dev and test not mixed.

Commit: "Score street retrieval with fine-type and hand-judged relevance".

## Report

Write the full report to the path the controller gives you; return only status, commit hashes, one-line test summary,
and concerns.
