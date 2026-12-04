# Shared core package (phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the pipeline modules that live in `ml/experiments/*` (flat imports plus `sys.path` edits) into an importable workspace package `coolhunter_core`, with no change in behaviour, so the API (phase 2, a separate plan) and the experiments share one implementation.

**Architecture:** A uv workspace at the repo root. The root project (`coolhunter-vision`, training code) stays where it is and gains a dependency on the new member `packages/core` (`coolhunter-core`, import name `coolhunter_core`, src layout, `uv_build` backend like the root). Modules move with `git mv` in four dependency-ordered steps; every importer is rewritten to package imports; no shims.

**Tech Stack:** uv workspaces, uv_build, unittest (existing), ruff, Python >=3.14.

**Spec:** `docs/superpowers/specs/2026-12-03-api-design.md` (sections "Repository layout (phase 1)", "Decisions settled after the builder check").

## Global Constraints

- Behaviour-preserving: no change to results, cache file formats, cache file names or the `catalog.json` layout, so existing local caches under `ml/datasets/` stay valid.
- Test count: the total across the root suite (`tests/`) and the core suite (`packages/core/tests/`) equals the baseline recorded in Task 0 (668 at last check) at the end of every task. Moved tests keep their assertions.
- Core tests live in `packages/core/tests/`. The shared fakes (`tests/embedder_fakes.py`) become `coolhunter_core/testing.py`, public in the package, because root tests import them too.
- Every importer of a moved module is rewritten to `from coolhunter_core.<module> import ...` (or `import coolhunter_core.<module> as ...`); no compatibility shims; no `sys.path` edits for moved code.
- torch is imported before faiss everywhere (the `index` module keeps its OpenMP setup at import).
- Moves use `git mv` so history follows. The `just` recipe names and CLI flags do not change.
- No new dependencies beyond the ones the moved code already uses (core declares them; root keeps its own list and adds `coolhunter-core`).
- Do not touch or stage `.beads/metadata.json`, `.env.example`. The owner must have committed their `pyproject.toml` / `uv.lock` edits before Task 1 (Task 0 checks).
- Never commit images, anything under `ml/datasets/`, `runs/`, or `*.pt`.
- Commits on master with explicit pathspecs (`git add <each path>`), plain imperative subject lines, NO Co-Authored-By, NO session id or link, NO mention of Claude/AI/agents/automation. Pre-commit hooks may reformat files and reject the first commit: after each commit run `git log -1 --format=%s` and `git status --short`, re-add and re-commit until the commit exists.
- Commit only when `uv run --locked ruff check`, `uv run --locked python -m unittest discover -s tests` and `uv run --locked python -m unittest discover -s packages/core/tests` are green (from Task 1 on).

## Review Focus

1. Existing local caches still valid: after the move, `just embedder-match` loads the catalog and indexes from cache without re-embedding (Task 5 equivalence run; no "images" progress lines).
2. Import order: a fresh interpreter that imports `coolhunter_core.fusion` (or `.index`) first and then `faiss` must not crash with the OpenMP clash (Task 2 keeps the subprocess tests from `test_embedder_index.py`, rewritten for the new import path).
3. Scripts run directly (`python ml/experiments/embedder_eval/run.py --help` and every subcommand's `--help`, the `just` recipes) resolve `coolhunter_core` with no `sys.path` edits (Task 5 smoke).
4. No leftover path hacks for moved code: `grep -rn "sys.path" ml tests` shows only edits for modules that stayed in `ml/experiments` (Task 5).
5. Training CLI and Vast scripts unaffected: `uv run --locked coolhunter-vision --help` still works and `tests/test_vast_*`, `test_screening`, `test_metrics` pass unchanged (Task 1 and Task 5).

---

### Task 0: Gate and baseline (no commits)

**Files:** none changed; scratch output goes to the session scratchpad directory, never to the repo.

- [ ] **Step 1: Owner edits committed.** `git status --short` must not list `pyproject.toml` or `uv.lock`. If it does, stop and tell the owner to commit or stash them.
- [ ] **Step 2: Python 3.14 dependency check.** In a throwaway venv (`uv venv` in the scratchpad), install `fastapi pydantic-settings python-multipart structlog dependency-injector httpx uvicorn gunicorn uvicorn-worker` with `--python 3.14`, then import each (`structlog`, `dependency_injector`, `fastapi`, `pydantic_settings`, `uvicorn_worker`, `gunicorn`). Also check the Docker base: `docker manifest inspect python:3.14-slim` (or report that Docker is not available). Report which passed. If any fails, STOP and ask the owner (options in the spec: lower the floor, lower floor for core and api only, or drop the dependency). Phase 1 itself does not need these packages, so a failure does not block Tasks 1-5 but must be raised before phase 2.
- [ ] **Step 3: Test baseline.** Run `uv run --locked python -m unittest discover -s tests` and record the "Ran N tests" number as BASELINE (expected 668, all passing, ruff clean). If not green, stop.
- [ ] **Step 4: Output baseline.** For two local OCEANS photos (one single-person, one with two or more people; pick from `ml/datasets/oceans-snaps/images/*/main.jpg`), run `just embedder-match --photo <photo> --outfit` once with the default strategy and once with `--strategy person_first`, saving the JSON to the scratchpad as `baseline-<n>-<strategy>.json`. Note the wall time of the first run (cache warm). Item `path` values are absolute local paths; that is fine, the comparison in Task 5 is on the same machine.

---

### Task 1: Workspace and an empty core package

**Files:**
- Create: `packages/core/pyproject.toml`, `packages/core/src/coolhunter_core/__init__.py`, `packages/core/tests/test_package.py`
- Modify: `pyproject.toml` (workspace, source, dependency), `Justfile` (add `test` recipe), `uv.lock` (regenerated)

**Interfaces:**
- Produces: importable `coolhunter_core` (empty `__init__`), a `just test` recipe that runs both suites, the core test directory.

- [ ] **Step 1: Write the failing test** `packages/core/tests/test_package.py`: `test_package_imports` asserts `import coolhunter_core` works and `coolhunter_core.__name__ == "coolhunter_core"`.
- [ ] **Step 2: Run** `uv run --locked python -m unittest discover -s packages/core/tests`; expect ModuleNotFoundError.
- [ ] **Step 3: Create the member.** `packages/core/pyproject.toml`: name `coolhunter-core`, version `0.1.0`, `requires-python = ">=3.14"`, build backend `uv_build` with the same `requires` pin as the root, dependencies `faiss-cpu>=1.16.0`, `numpy`, `open-clip-torch>=4.2.2`, `opencv-python>=5.1.0.95`, `pillow`, `pycocotools>=2.0.11`, `timm>=1.0.31`, `torch>=2.15.0`, `torchvision>=0.29.2`, `transformers>=5.25.1`, `ultralytics>=8.4.220` (same constraints as the root). Root `pyproject.toml`: add `[tool.uv.workspace] members = ["packages/*"]`, `[tool.uv.sources] coolhunter-core = { workspace = true }` and `coolhunter-core` to `dependencies`; change nothing else. Run `uv lock` then `uv sync --locked`.
- [ ] **Step 4: `just test` recipe** running `uv run --locked python -m unittest discover -s tests` then the same for `packages/core/tests`.
- [ ] **Step 5: Verify.** `just test` passes with total BASELINE + 1; `uv run --locked ruff check` clean; `uv run --locked coolhunter-vision --help` works.
- [ ] **Step 6: Commit** `git add packages/core pyproject.toml uv.lock Justfile` (list files) with message "Add the core package to a uv workspace".

---

### Task 2: Leaf modules: index, fusion, embedders, catalog, fakes

**Files:**
- Move (`git mv`): `ml/experiments/embedder_eval/{index,fusion,embedders,catalog}.py` -> `packages/core/src/coolhunter_core/{index,fusion,embedders,catalog}.py`; `tests/embedder_fakes.py` -> `packages/core/src/coolhunter_core/testing.py`; tests `test_embedder_index.py`, `test_embedder_embedders.py`, `test_embedder_catalog.py`, `test_fusion.py` -> `packages/core/tests/`
- Modify: every importer of these (grep: `run.py`, `pipeline.py`, `street_set.py`, `street_score.py`, `retrieval_metrics.py`, `eval_a.py`, `attributes/attribute_labels.py`, and all tests importing `embedder_fakes`, `catalog`, `fusion`, `index`)

**Interfaces:**
- Produces: `coolhunter_core.index` (`build_index`, `search`, `rows_by_class`, `ids_digest`), `coolhunter_core.fusion` (`rrf`, `rrf_scored`, `deep_lists`, `fused_top`, `INPUTS`, `FUSED`, `DEPTH`), `coolhunter_core.embedders` (`load_embedder`, embedder classes), `coolhunter_core.catalog` (`ARTICLE_TYPE_TO_CLASS`, `load_catalog`, `cached_catalog`), `coolhunter_core.testing` (every name `embedder_fakes` exported). Signatures and behaviour unchanged.
- Consumes: nothing from earlier tasks except the package.

- [ ] **Step 1: Move the files** with `git mv`, then rewrite imports inside the moved modules (`fusion` imports `index`: use `from coolhunter_core.index import search`). Drop the "Import this after the test has put ... on sys.path" note in `testing.py`.
- [ ] **Step 2: Rewrite importers** across `ml/` and `tests/`. Remove the `sys.path` entries that only existed to reach `embedder_eval` modules which have moved; keep entries for modules that remain there (e.g. `street_set`, `judging`, `run`). The two subprocess scripts inside `test_embedder_index.py` (they put the folder on `sys.path` and `import index`) must instead `import coolhunter_core.index`, still asserting that importing it first and then `faiss` works.
- [ ] **Step 3: Run** both suites and ruff; total = BASELINE + 1 (Task 1's test), no test lost or failing.
- [ ] **Step 4: Commit** each moved/changed path explicitly: "Move the retrieval building blocks into the core package".

---

### Task 3: Segmentation and people

**Files:**
- Move: `ml/experiments/embedder_eval/queries.py` -> `coolhunter_core/segmentation.py`; `ml/experiments/outfit_assembly/person_masks.py` -> merged into `coolhunter_core/people.py` together with `predict` and `detect` from `ml/experiments/oceans_snaps/people.py`
- Move tests: `test_embedder_queries.py` -> `packages/core/tests/test_segmentation.py`; `test_outfit_person_masks.py` and the `predict`/`detect` tests of `test_oceans_people.py` -> `packages/core/tests/test_people.py`
- Modify: `oceans_snaps/people.py` keeps `classify`, `tag`, `PROMINENT`, the CLI, and imports `detect` from core; all importers of `queries`, `person_masks`, `people.predict/detect`

**Interfaces:**
- Produces: `coolhunter_core.segmentation` (`crop`, `best_per_slot`, `segmenter_queries`, `source_queries`), `coolhunter_core.people` (`predict(model, path, conf=0.3, **options)`, `detect(model, path, conf=0.3)`, `person_masks(model, path, conf=0.3)`, `DEFAULT_WEIGHTS`). Signatures unchanged. `oceans_snaps/people.py` still exposes `classify`, `tag`, and (re-exported by import) the names its own tests use.
- Rule for straddling functions: split without changing behaviour; the golden file and existing tests decide.

- [ ] **Step 1: Move and merge**, fixing internal imports (`person_masks` no longer needs its `sys.path` edit; `people.py` in `oceans_snaps` now imports `from coolhunter_core.people import detect`).
- [ ] **Step 2: Split the tests**: the evaluation half of `test_oceans_people.py` (`classify`, `tag`) stays in `tests/`; the detection half moves. Rewrite importers.
- [ ] **Step 3: Run** both suites and ruff; total unchanged from Task 2's.
- [ ] **Step 4: Commit**: "Move segmentation and person detection into the core package".

---

### Task 4: Association and person-first

**Files:**
- Move: `outfit_assembly/associate.py` -> `coolhunter_core/association.py`; `outfit_assembly/person_first.py` -> `coolhunter_core/person_first.py`; tests `test_outfit_associate.py` -> `packages/core/tests/test_association.py`, `test_outfit_person_first.py` -> `packages/core/tests/test_person_first.py`
- Modify: importers (`pipeline.py`, `benchmark.py`, `outfit_build.py`, `presence.py`, `presence_build.py`, tests that import `associate` or `person_first`), including the two `sys.path` edits inside `person_first.py` which disappear

**Interfaces:**
- Produces: `coolhunter_core.association` (every name `associate.py` exports: `associate`, `dedupe`, `share`, `MIN_SHARE`, `MARGIN`, `REGIONS`, `REGION_GROUP`, `PAIRED`, `PROXIMITY_CLASSES`, split and dedupe constants), `coolhunter_core.person_first` (`STRATEGIES`, `segment_photo`, `crop_box`, `person_first_entries`, constants). Unchanged.
- Consumes: `coolhunter_core.segmentation`, `coolhunter_core.people`.

- [ ] **Step 1: Move**, rewrite internal imports (`person_first` imports `association` and `segmentation`).
- [ ] **Step 2: Rewrite importers; run** both suites and ruff; total unchanged.
- [ ] **Step 3: Commit**: "Move association and the person-first strategy into the core package".

---

### Task 5: Matcher, cleanup and equivalence

**Files:**
- Move: `embedder_eval/pipeline.py` -> `coolhunter_core/matcher.py`; `test_embedder_pipeline.py` and `test_outfit_matcher.py` -> `packages/core/tests/test_matcher.py` (two files may stay two: `test_matcher.py`, `test_outfit_matcher.py`); `tests/outfit_golden_whole.json` moves next to the tests that read it
- Modify: `run.py` (imports `Matcher`, `OutfitMatcher`, `STRATEGIES` from core; drop the "pipeline puts outfit_assembly on sys.path" dependency), remaining `outfit_assembly` and `attributes` modules, `Justfile` (nothing but test), `ml/README.md`, `docs/HANDOFF.md` section 1 layout line, `ml/experiments/embedder_eval/README.md` and `outfit_assembly` docs where they name moved modules

**Interfaces:**
- Produces: `coolhunter_core.matcher` (`mask_box`, `SingleRetriever`, `RrfRetriever`, `Matcher`, `OutfitMatcher`; signatures and the output dict unchanged).

- [ ] **Step 1: Move and rewrite**, remove `sys.path` edits that pointed at moved modules.
- [ ] **Step 2: Cleanup scan.** `grep -rn "sys.path" ml tests`: every remaining hit must be for a module that stayed under `ml/experiments` or `scripts/`; remove the rest. `grep -rn "^import \(associate\|person_first\|person_masks\|fusion\|queries\|index\|catalog\|embedders\|pipeline\)\|^from \(...same names...\) import" ml tests` returns nothing.
- [ ] **Step 3: Suites.** Both suites and ruff green; total equals BASELINE + 1.
- [ ] **Step 4: Smoke.** `uv run --locked python ml/experiments/embedder_eval/run.py --help` and `--help` for each subcommand (`a sheets score match street-build street-score outfit-build outfit-score strategy-bench presence-build presence-score`); `uv run --locked python ml/experiments/outfit_assembly/assign.py --help` and `presence.py --help`; `uv run --locked coolhunter-vision --help`. All exit 0.
- [ ] **Step 5: Equivalence.** Re-run the four baseline commands from Task 0 into `after-<n>-<strategy>.json` and compare with the baselines (`diff`, or a JSON load and compare ignoring nothing). They must be identical. The run must load from cache (no embedding progress lines) and take about the baseline wall time. Any difference: stop and report, do not commit.
- [ ] **Step 6: Docs.** Update the layout lines (`ml/README.md` "Planned" `api/` bullet stays; add the `packages/core` description; HANDOFF section 1 layout) so they name `packages/core`.
- [ ] **Step 7: Commit** moved and changed paths explicitly: "Move the matcher into the core package and drop the path edits".

---

## Self-review notes

- Spec coverage: layout and moves (Tasks 1-5), tests rule (Global Constraints), boundaries for `people.py` and `queries.py` (Task 3), behaviour preserved (Task 5 equivalence, golden file), Python 3.14 and Docker gate (Task 0). Phase 2 items (build-index command, relative catalog paths, API, Docker) are deliberately absent; caches must not change in this phase.
- `embedder_fakes` becomes `coolhunter_core.testing`; its `import torch` then `import faiss` order is kept.
