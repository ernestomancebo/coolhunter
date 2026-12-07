# API service and shared core package: design

Bead: coolhunter-vision-z9a. Status: phase 1 (core package) done. Phase 2 (the API) is superseded by `2026-12-04-api-design.md`; read this file for phase 1 and the Docker and process decisions that still stand.

## Intent

Wrap the working pipeline (street photo -> garment segmentation -> people -> embedding -> class-filtered similarity
search -> per-person outfit) in a service. The first caller is the owner, from a CLI; a simple web page for manual
testing comes next. The pipeline code lives today in `ml/experiments/*` as flat modules joined by `sys.path` edits, so
the first step is to make the working parts an importable package, then build the API on it.

## Goals

- One implementation of the pipeline, imported by the experiments and by the API. No copies.
- `POST /v1/match`: multipart photo in, per-person JSON out (the existing outfit schema, as pydantic models).
- Catalog product images served as static files, so a client can show each matched item.
- Docker image with a live-reload `dev` target (uvicorn) and a frozen `prod` target (gunicorn with uvicorn workers);
  docker-compose with the API service and volumes, ready for extra services later.
- Pydantic models for request/response schemas; `pydantic-settings` for configuration (environment variables).
- structlog for logging; dependency-injector for wiring.
- A CLI client (`match photo.jpg`) and a single-file test web page.

## Non-goals

- Storing uploads or garment crops. Nothing from an uploaded photo is written to disk or logged.
- Authentication, rate limiting, public deployment. The catalog images are Myntra (licence unverified, bead e0y), so
  the service stays internal and binds 127.0.0.1.
- Attributes (colour, pattern), catalog refresh jobs, model versioning beyond reporting ids in each response.
- Moving the segmenter training code (`src/coolhunter_vision`, `scripts/`, `runs/`). See "Left out".
- Changing retrieval, association or segmentation behaviour. Phase 1 is behaviour-preserving.

## Anti-goals (a failure even if it works)

- Two diverging copies of association, fusion or retrieval code.
- A fat API image that carries training dependencies (vastai, albumentations, pycocotools training use).
- Photo bytes, EXIF, GPS or file names appearing in logs or responses.
- A refactor that changes the committed evaluation numbers (golden files and the 668 tests must stay green).

## Approaches considered

- **A. uv workspace with a shared core package (chosen by the owner).** Members: `packages/core`, `api/`, and the
  existing root project. The API image installs core and api only. Cost: a real refactor first, and the root
  `pyproject.toml` changes.
- B. One package with extras: smaller change, but training and serving share one dependency graph and the image
  depends on extras discipline.
- C. Copy modules into `api/`: fastest start, two copies drift. Ruled out.

## Design

### Repository layout (phase 1)

```
pyproject.toml            workspace root + the existing training project (coolhunter-vision), unchanged behaviour
packages/core/            package `coolhunter_core` (src layout, own pyproject)
api/                      package `coolhunter_api` (own pyproject, Dockerfile, tests)
ml/experiments/           experiments; import coolhunter_core, no sys.path edits for core code
tests/                    existing tests; core tests move to packages/core/tests, api tests live in api/tests
docker-compose.yml
```

Moves into `coolhunter_core` (names are the owner's to rename; these are the proposal):

| New module | From |
| --- | --- |
| `segmentation` (segmenter inference, `crop`, `segmenter_queries`, `best_per_slot`, `source_queries`) | `embedder_eval/queries.py` |
| `people` (person masks, `detect`) | `outfit_assembly/person_masks.py`, the detector part of `oceans_snaps/people.py` |
| `association` (`associate`, `dedupe`, `REGIONS`, constants) | `outfit_assembly/associate.py` |
| `person_first` (strategy B, kept behind the switch) | `outfit_assembly/person_first.py` |
| `embedders`, `index`, `fusion`, `catalog` (loader, no dataset-specific paths hard coded) | `embedder_eval/{embedders,index,fusion,catalog}.py` |
| `matcher` (`Matcher`, `SingleRetriever`, `RrfRetriever`, `OutfitMatcher`) | `embedder_eval/pipeline.py` |

Stays in `ml/experiments/`: everything that evaluates, labels or scores (`eval_a`, `street_*`, `judge*`,
`retrieval_metrics`, `outfit_build/score`, `assign`, `presence_*`, `benchmark`, `run.py`) and the OCEANS fetchers.
The experiments' tests keep running from the root with the same commands; core tests move with the code.

Rules for phase 1: move with `git mv` so history follows; imports change, behaviour does not; torch is still imported
before faiss; the `just` recipes keep working; the existing golden file `outfit_golden_whole.json` and all 668 tests
pass unchanged in count.

### API (phase 2)

- **Settings** (`pydantic-settings`, env prefix `COOLHUNTER_`): segmenter weights path, person model weights path,
  embedder ids and pinned revisions, catalog directory, index cache directory, static catalog images directory, max
  upload bytes, max pixels, default `k`, `people` default, log level, host (default 127.0.0.1).
- **Container** (dependency-injector, declarative): singletons for settings, logger setup, the loaded models, the
  catalog and indexes, and the `OutfitMatcher`; the FastAPI app gets the container wired at startup. Models load once
  at startup (lifespan), not per request. Tests override providers with the existing fakes.
- **Endpoints**: `POST /v1/match` (multipart: `photo`; form fields `k` default 5, `people` default true, optional
  `strategy`: `whole` default or `person-first`); `GET /healthz` (process up); `GET /readyz` (models and catalog
  loaded); `GET /catalog/{path}` static product images from a mounted directory; `GET /` the test page.
- **Response** (pydantic): `photo` is not echoed (no file names); `people[]` with `person {index, box, score}` and
  `garments[]` (class, score, box, mask polygon, region, association {status, share, reason}, `matches[]` (see GLOSSARY.md: Garment, Product, Match; not "items") {product_id,
  class, score, image_url}); `unassigned[]`; `notes[]`; `versions` {segmenter id, embedder ids and revisions, catalog
  id}. The schema must not reveal how a garment was assigned beyond the association block. Garment ids inside a
  response are `<index>-s<k>` style and never contain the person index.
- **Upload handling**: accept JPEG/PNG/WebP only; reject over `max upload bytes` or `max pixels` with 413/422; decode
  with PIL, apply EXIF orientation, then discard metadata; the pipeline works on the in-memory pixels; no temp files.
- **Errors**: 422 for invalid input; 503 until ready; no stack traces in bodies. Pipeline failures return a structured
  error with a request id.
- **Concurrency** (builder's call to confirm): the pipeline is CPU-heavy, runs in a worker thread, one at a time by
  default (semaphore), so concurrent requests queue instead of thrashing the CPU.
- **Logging** (structlog, JSON in containers, console in dev): one `request` event per call with request id, duration,
  image dimensions, people count, garment count, timings per stage (segment, people, embed, search). Never image
  bytes, file names, EXIF or response bodies.
- **Docker and processes** (owner's decision: two modes). One Dockerfile with two targets built from the same
  workspace (core + api only; CPU torch; weights and the 15 GB catalog never baked in):
  - `dev`: runs `uvicorn --reload` for live reload; includes dev dependencies; compose bind-mounts the source
    (`api/`, `packages/core/`) so edits restart the server. Each reload reloads the models, so it is slow by nature;
    tests use the fakes instead.
  - `prod`: frozen. Installed from the lockfile (`uv sync --frozen --no-dev`), no source mounts, no reload, non-root
    user, started with `gunicorn -k uvicorn_worker.UvicornWorker` (package `uvicorn-worker`).
  - Compose (owner's decision: a single file): `docker-compose.yml` defines two services built from the two targets
    and selected with profiles: `api` (target `prod`, profile `prod`) and `api-dev` (target `dev`, profile `dev`, source
    bind-mounted). Both use the same port (`127.0.0.1:8000:8000`) and the same read-only volumes for models, catalog
    images and the index cache; the profiles keep them from running together. `just` recipes wrap
    `docker compose --profile dev|prod up`. No override file.
  - Worker count (my call): default **1** gunicorn worker, configurable. Each worker loads its own copy of the two
    embedders, the segmenter, the person model and the FAISS indexes, and the pipeline already serialises runs inside a
    process, so extra workers multiply memory and compete for the same CPU cores without adding throughput on a single
    CPU box. Models are loaded in the worker (lifespan), never with gunicorn `--preload` (forking after torch has
    initialised is unsafe). Graceful timeout and request timeout are set above the longest expected pipeline run.
- **CLI client**: `coolhunter-api match photo.jpg [--url ...] [--k 5] [--no-people]` posts the photo and prints the JSON
  (httpx). Separate from the existing `coolhunter-vision` training CLI.
- **Test web page**: one static HTML file served at `/`; pick a photo, call `/v1/match`, draw boxes and mask outlines
  over the local photo, list the matches with their catalog images. No external URLs, no build step.

### Constraints

- Python >=3.14 is the project floor today. Phase 0 of the plan must confirm that `dependency-injector`,
  `structlog`, `fastapi`, `pydantic-settings`, `python-multipart` and `httpx`, `gunicorn` and `uvicorn-worker` install and run on it with torch and faiss
  (and that the Docker base image offers it); if one does not, say so before building around it.
- No images, nothing under `ml/datasets/` or `runs/` committed. OCEANS photos never leave the machine.
- Commits on master with explicit pathspecs, plain imperative subjects, no attribution lines or session links.
- The owner's uncommitted edits (`pyproject.toml` adds `pre-commit`; `.env.example`; `uv.lock`; the attributes spec) are
  not touched. The workspace conversion rewrites `pyproject.toml` and `uv.lock`, so those must be committed or
  stashed by the owner first.

## Decisions settled after the builder check (my calls, owner to confirm)

- **Python floor.** Resolution check: `fastapi`, `pydantic-settings`, `python-multipart`, `structlog`,
  `dependency-injector` (4.49.1), `httpx`, `uvicorn`, `gunicorn` (27.0.1) and `uvicorn-worker` (0.4.0) all resolve for 3.14. Wheels for `dependency-injector` and the
  Docker base image on 3.14 are not verified. Phase 0 is a gate: if any of them fails to install or import with
  torch and faiss on 3.14, stop and ask the owner (options: lower the floor for the whole workspace, a lower floor
  for core and api only, or drop that dependency). Nothing else is built before the gate passes.
- **Test runner (owner's decision, after the move).** pytest replaces unittest as the runner; the existing `TestCase`
  classes run unchanged and are converted file by file. Faker upgrades the shared fakes (catalog rows, person boxes),
  seeded, imported lazily so `coolhunter_core` has no Faker dependency at runtime.
- **Tests.** The count stays 668 across the root suite and the core suite together. The root project depends on
  `coolhunter_core` as a workspace dependency. Every importer is rewritten to the new names; no shims or `sys.path`
  edits for moved code. `just` recipes keep their names.
- **Boundaries.** `oceans_snaps/people.py`: `predict` and `detect` move to core; `classify`, `tag` and the OCEANS
  subset logic stay. `queries.py`: the pipeline functions move; anything evaluation-only stays. A function that
  straddles the line is split without changing its behaviour; the golden file decides.
- **Catalog on disk.** The Myntra layout (`fashion-dataset/styles.csv`, `images/<id>.jpg`, `styles/<id>.json`) is the
  only supported layout for now. The catalog cache stores paths relative to the catalog root. `image_url` is
  `/catalog/<id>.jpg`. The index cache is built offline by an explicit core command (`build-index`) and mounted
  read-only; the API never builds an index at startup. If the cache is missing or does not match the catalog, `/readyz`
  fails with a message that names the command to run.
- **Weights.** Segmenter: `runs/final/segmenter-12cls-960-epoch75.pt` (the final model). The person model
  `yolo11n-seg.pt` is a file in the models volume, not downloaded at runtime. FashionCLIP and DINOv2 come from a mounted
  Hugging Face cache with pinned revisions, and the container runs with `HF_HUB_OFFLINE=1`. Nothing downloads at
  startup.
- **Response schema source.** The current structure is the dict `OutfitMatcher.match` returns (see its docstring).
  New work in phase 2: mask polygons (contours of the mask, simplified), `image_url` replacing the absolute item `path`,
  `versions`, and dropping `photo`. Existing item fields (`id`, `score`, `article_type`, `colour`, `ranks`) stay.
- **Strategy `person-first`.** Same code path, same response schema, no extra models; covered by one test with fakes.
- **Concurrency.** One pipeline run at a time, at most 4 waiting; a request that finds the queue full, or waits longer
  than a configured timeout, gets 503 with `Retry-After`.

## Left to the builder

Exact module names, the mask polygon simplification tolerance, test layout inside each package, the pydantic model
field names beyond those listed, compose file details (healthcheck, restart policy), image base and CPU torch index.

## Left out for now (owner to decide later)

- Moving the segmenter training code and `scripts/` under `ml/`. `ml/README.md` defers it until the 100-epoch run
  finishes; it stopped at epoch 75, so it is now possible, but it is independent of this work. My call: not part of
  this change.
- Whether the Myntra catalog stays the served catalog (bead e0y).

## Order of work

1. Phase 0: dependency and Python 3.14 check (small spike, no commits).
2. Phase 1 plan: workspace and core package, behaviour-preserving.
3. Phase 2 plan: API, container, Docker, CLI client, test page.
