# API skeleton (plan 2a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the `packages/api` workspace member (`coolhunter_api`) with its domain, ports, use cases, fakes, settings, logging, errors, container and tested import-linter contracts. Everything runs against fakes, with no network, model or Redis. Also extract a catalog-free garment finder from `coolhunter_core.matcher.OutfitMatcher` without changing its outputs, so that plan 2b's `CoreGarmentFinder` can wrap it.

**Architecture:** Clean architecture in one module: `coolhunter_api.{domain, application, infrastructure, entrypoints, platform}`, plus a composition root at `coolhunter_api/container.py`. The root sits outside `platform`, so `platform` never imports inward. Use cases are plain classes with `async def __call__`, written against `Protocol` ports. They receive plain values (ints, strings), never the pydantic `Settings` object. Fakes live in `coolhunter_api.testing` (public, like `coolhunter_core.testing`). Contracts live in `packages/api/pyproject.toml` under `[tool.importlinter]` with `root_packages = ["coolhunter_api", "coolhunter_core"]`. Core is treated as internal so its submodules (such as `coolhunter_core.index`) can be forbidden, indirect imports included.

**Tech Stack:** Python >=3.14, uv workspace, uv_build, pydantic, pydantic-settings, dependency-injector, structlog, import-linter, pytest (`--import-mode=importlib`), Faker (seeded), ruff.

**Spec:** `docs/superpowers/specs/2026-12-04-api-design.md` is authoritative (sections Architecture, Settings, Flow, Settled decisions). Also ADRs 0001-0003. Terms follow `GLOSSARY.md`.

## Global Constraints

- **Scope is 2a only.** No real VLM, SerpAPI, Redis, LangGraph graph, FastAPI routes, Docker or CLI. `entrypoints/` stays an empty package.
  - Dependencies added now: `pydantic`, `pydantic-settings`, `dependency-injector`, `structlog` (runtime); `faker` (extra `testing`); `import-linter` (root dev group).
  - Plan 2b adds `coolhunter-core`, `fastapi`, `tenacity`, `httpx`, `redis`, `langgraph`, `langchain-openai`, `sqlalchemy[asyncio]` (the extra brings `greenlet`, without which the async module cannot import) and `aiosqlite` when they are first imported.
- **Domain and application stay framework-free.** They import none of: `langgraph`, `langchain*`, `fastapi`, `redis`, `torch`, `numpy`, `sqlalchemy`, `aiosqlite`, `pydantic_settings`, `structlog`, `dependency_injector`, `tenacity`, `httpx`, `faker`, `coolhunter_core`. Besides the stdlib (`asyncio`, `hashlib`, `json`, `unicodedata`, `re`, `typing`, `datetime`, `decimal`) they may import `pydantic`, which is the models library only; the `Settings` class and `pydantic_settings` stay out. From `platform` they may import `coolhunter_api.platform.errors` and nothing else.
- **No catalog index.** No `coolhunter_api` module imports `coolhunter_core.index`, `coolhunter_core.catalog` or `coolhunter_core.matcher` (faiss thread setup, ADR 0002).
- **Domain models** are pydantic `BaseModel`s with `model_config = ConfigDict(frozen=True, extra="forbid")`. Any field holding bytes uses `Field(repr=False, exclude=True)`. The API's response schemas are separate pydantic models in `entrypoints` (plan 2b); the domain models are never returned directly. Nothing from a photo, crop, thumbnail or description is logged.
- **Tests** live in `packages/api/tests/` in pytest style (plain functions, fixtures).
  - Async use cases are driven with `asyncio.run(...)` (no pytest-asyncio).
  - Faker is always seeded (`fake` fixture, seed 0). It is imported only inside helpers that take a `faker.Faker`, never when `coolhunter_api.testing` is imported.
  - Settings are built with `Settings(_env_file=None, **overrides)` after a fixture clears every `COOLHUNTER_*` variable with `monkeypatch.delenv`. No test reads the developer's environment or a `.env`.
- **Owner's files.** Do not touch, stage or commit `.env.example`, `README.md`, `AGENTS.md`, `docs/agents/` or `.beads/metadata.json`. Never commit images, `ml/datasets/`, `runs/` or `*.pt`.
- **Installs.** Never install anything into the project `.venv` except through `uv sync --locked`. `VIRTUAL_ENV` points at the project, so every `uv pip` call must pass `--python <path>`.
- **Commits.** On master, with explicit pathspecs (`git add <each path>`) and plain imperative subject lines. NO Co-Authored-By, NO session id or link, NO mention of Claude/AI/agents/automation. Pre-commit hooks (ruff, ruff-format, gitleaks) may rewrite files and reject the first attempt. After each commit run `git log -1 --format=%s` and `git status --short`; re-add and re-commit until the commit exists.
- **Commit gate (every task):** `uv run --locked ruff check && uv run --locked pytest` is green, and the collected total equals the previous task's total plus the tests the task adds (Task 1 starts from BASELINE, recorded in Task 0). From Task 2 on, `uv run --locked lint-imports --config packages/api/pyproject.toml` must also exit 0.

## Review Focus

1. **Contracts bite.** The architecture test plants each forbidden import in a copy of the tree and sees `BROKEN`; a clean copy passes first (Task 2, extended in Task 10).
2. **Application is truly framework-free.** Application imports the domain, its ports and `platform.errors` only; pydantic is allowed as the models library, but no settings, web, graph or storage package arrives, directly or through `platform`.
3. **Caps.** The per-photo garment cap picks the highest scores deterministically (Task 8). The monthly cap is reserved in the `QuotaStore` after description, for cache misses only: garments that fit are searched best score first, the rest become notes, and `SearchCapExhausted` (503) is raised only when none of the needed searches can run (Task 9).
4. **Partial results.** In `MatchOutfit` one failing garment becomes a note, and every other garment and person is still returned. Only a request that needs searches and can run none of them aborts (Task 9).
5. **Secrets and privacy.** Keys are `SecretStr`. `repr(settings)`, `model_dump_json()` and log output never contain a key, image bytes or a description (Task 4).
6. **Core extraction preserves behaviour.** Both golden files pass unchanged: the existing whole-photo one, and a person_first one recorded before the change. The new core module imports neither faiss nor `coolhunter_core.index` (Task 11).

---

### Task 0: Phase gate and baseline (no commits)

**Files:** none changed. Scratch output goes to the session scratchpad (`$SCRATCH` below), never to the repo.

- [ ] **Step 1: Clean tree.** `git status --short` lists only the owner's files (`.env.example`, `README.md`, `AGENTS.md`, `docs/agents/`, possibly `.beads/metadata.json`). If `pyproject.toml`, `uv.lock` or anything under `packages/` is modified, stop and ask the owner.
- [ ] **Step 2: Python 3.14 install check in a throwaway venv.**
  - Create it: `uv venv --python 3.14 $SCRATCH/gate-venv`.
  - Install: `uv pip install --python $SCRATCH/gate-venv/bin/python pydantic-settings dependency-injector structlog import-linter faker pytest fastapi python-multipart tenacity httpx redis langgraph langchain-openai "sqlalchemy[asyncio]" aiosqlite`.
  - Check imports: `$SCRATCH/gate-venv/bin/python -c "import pydantic_settings, dependency_injector, structlog, importlinter, grimp, faker, fastapi, tenacity, httpx, redis, langgraph, langchain_openai, sqlalchemy, aiosqlite, greenlet; from langgraph.graph import StateGraph; print('ok')"` prints `ok`.
  - Check the CLI: `$SCRATCH/gate-venv/bin/lint-imports --help` exits 0.
  - Record each package's installed version. Expected: everything installs from wheels or builds cleanly.
  - If a 2a package fails (`pydantic-settings`, `dependency-injector`, `structlog`, `import-linter`/`grimp`, `faker`): STOP and ask the owner.
  - If only a 2b package fails (`langgraph`, `langchain-openai`, `redis`, `tenacity`, `httpx`, `fastapi`): report it, continue with 2a, and flag it as a 2b blocker.
  - Delete `$SCRATCH/gate-venv` afterwards.
- [ ] **Step 3: Test baseline.** `uv run --locked ruff check` is clean and `uv run --locked pytest -q` is all green. Record the passed count as BASELINE.
- [ ] **Step 4: Golden coverage.** `uv run --locked pytest packages/core/tests/test_outfit_matcher.py -q` passes; it contains `test_default_strategy_output_is_unchanged`. Record the count.

---

### Task 1: The api workspace member

**Files:**
- Create: `packages/api/pyproject.toml`, `packages/api/src/coolhunter_api/__init__.py`, `packages/api/src/coolhunter_api/{domain,application,infrastructure,entrypoints,platform}/__init__.py` (docstring only), `packages/api/tests/conftest.py`, `packages/api/tests/test_package.py`
- Modify: root `pyproject.toml` and `uv.lock`. In `pyproject.toml`: the dev group gains `coolhunter-api` and `import-linter`; add `[tool.uv.sources] coolhunter-api = { workspace = true }`; set `testpaths = ["tests", "packages/core/tests", "packages/api/tests"]`.

**Interfaces:**
- Produces: an importable `coolhunter_api` with its five layer packages, and two fixtures. `fake` is a Faker seeded with 0, imported inside the fixture as in `packages/core/tests/conftest.py`. `clean_env` deletes every `COOLHUNTER_*` variable.

- [ ] **Step 1: Write the failing test** `test_package.py`: `test_layers_import` imports `coolhunter_api` and each of the five subpackages and checks `__name__`.
- [ ] **Step 2: Run** `uv run --locked pytest packages/api/tests -q`. Expect a collection error or ModuleNotFoundError (neither the testpath nor the package exists yet).
- [ ] **Step 3: Create the member.**
  - `packages/api/pyproject.toml`: name `coolhunter-api`, version `0.1.0`, `requires-python = ">=3.14"`, `uv_build` backend with the root's `requires` pin (`uv_build>=0.13.1,<0.14.0`), dependencies `pydantic`, `pydantic-settings`, `dependency-injector`, `structlog`, and `[project.optional-dependencies] testing = ["faker"]`.
  - Do NOT add the api to the root `[project] dependencies`; the training project does not need it. It enters the dev environment through the dev group.
  - Run `uv lock`, then `uv sync --locked`.
- [ ] **Step 4: Verify.**
  - `uv run --locked pytest -q` total = BASELINE + 1.
  - `uv run --locked python -c "import coolhunter_api"` and `uv run --locked lint-imports --help` exit 0.
  - `uv run --locked coolhunter-vision --help` still works, and ruff is clean.
- [ ] **Step 5: Commit** `git add packages/api/pyproject.toml packages/api/src packages/api/tests pyproject.toml uv.lock` with the message "Add the api package to the workspace".

---

### Task 2: Import-linter contracts and the architecture test

**Files:**
- Modify: `packages/api/pyproject.toml` (`[tool.importlinter]` and its contracts), `Justfile` (new recipe `lint-imports` running `uv run --locked lint-imports --config packages/api/pyproject.toml`)
- Create: `packages/api/tests/test_architecture.py`

**Interfaces:**
- Produces six contracts (names exact, `include_external_packages = true`):
  1. **"Layers point inward"**: `type = "layers"`, `containers = ["coolhunter_api"]`, `layers = ["entrypoints", "infrastructure", "application", "domain"]`. Task 10 inserts `container` between `entrypoints` and `infrastructure`.
  2. **"Domain and application import no framework"**: forbidden. Sources `coolhunter_api.domain` and `coolhunter_api.application`. Forbidden modules: `langgraph`, `langchain`, `langchain_core`, `langchain_openai`, `fastapi`, `starlette`, `redis`, `torch`, `numpy`, `sqlalchemy`, `aiosqlite`, `pydantic_settings`, `structlog`, `dependency_injector`, `tenacity`, `httpx`, `faker`, `coolhunter_core`.
  3. **"Domain and application use platform only for errors"**: forbids `coolhunter_api.platform`, with `ignore_imports = ["coolhunter_api.domain.** -> coolhunter_api.platform.errors", "coolhunter_api.application.** -> coolhunter_api.platform.errors"]`.
  4. **"Platform depends on no layer"**: forbidden. Source `coolhunter_api.platform`; forbidden modules are the four layers.
  5. **"The API never loads the catalog index"**: forbidden. Source `coolhunter_api`; forbidden modules `coolhunter_core.index`, `coolhunter_core.catalog`, `coolhunter_core.matcher`.
  6. **"Production code never imports the fakes"**: forbidden. Sources are the four layers and `coolhunter_api.platform`; forbidden modules `coolhunter_api.testing` and `faker`.
- Fallback: import-linter may reject a contract because a listed module is not in its graph yet (an external that nothing imports yet, or `coolhunter_api.testing` before Task 6).
  - First, keep the module listed if the tool accepts it.
  - Otherwise, drop it with a `# added in Task N` comment and add it back in the task that creates it.
  - Record which modules needed this.

- [ ] **Step 1: Write the test first**, that copies the tree, plants a forbidden import and asserts the contract breaks.
  - Helpers: `REPO = Path(__file__).resolve().parents[3]`. `_lint(cwd, pythonpath)` runs `lint-imports --config pyproject.toml` (executable from `shutil.which`, or next to `sys.executable`) with `env = {**os.environ, "PYTHONPATH": str(pythonpath)}`.
  - `test_every_layer_package_exists`.
  - `test_contracts_hold_on_the_real_tree`: cwd `packages/api`; return code 0; `"Contracts:"` in stdout.
  - Fixture `tree_copy`: copy `packages/api/src/coolhunter_api` to `tmp_path/src/coolhunter_api` (ignore `__pycache__`) and `packages/api/pyproject.toml` to `tmp_path`. Lint with `PYTHONPATH=tmp_path/src` so the copy shadows the editable install; `coolhunter_core` still resolves from the workspace venv.
  - `test_planted_forbidden_import_is_caught`, parametrised over PLANTS:
    - `domain_imports_pydantic_settings`: `domain/planted.py` holds `import pydantic_settings`.
    - `application_imports_structlog`: `application/planted.py` holds `import structlog`.
    - `application_imports_langgraph`: `import langgraph`. It is not installed in 2a, so this proves the contract bites on the name alone.
    - `application_imports_infrastructure`.
    - `domain_imports_application`.
    - `domain_imports_platform_settings`: `from coolhunter_api.platform import settings`.
    - `infrastructure_imports_core_index`: `import coolhunter_core.index`.
  - For each plant: the clean copy returns 0 first, and the planted copy returns non-zero with `BROKEN` in stdout. Also assert that the copy was linted rather than the installed tree, by checking that the clean and planted runs give different output.
- [ ] **Step 2: Run** `uv run --locked pytest packages/api/tests/test_architecture.py -q`. Expect failures (no config yet).
- [ ] **Step 3: Add the contracts.** Run `uv run --locked lint-imports --config packages/api/pyproject.toml` from the repo root and from `packages/api`. Both print `Contracts: 6 kept, 0 broken`, or the adjusted number recorded under the fallback.
- [ ] **Step 4: Verify.**
  - Full gate green; total = previous + 2 + the number of plants.
  - If `application_imports_langgraph` does not break (grimp may ignore uninstalled externals), keep the plant but mark it `xfail(strict=True, reason=...)`, and raise it in the hand-off. Plan 2b's real `langgraph` dependency then turns it into a hard test.
- [ ] **Step 5: Commit** `git add packages/api/pyproject.toml packages/api/tests/test_architecture.py Justfile` with the message "Enforce the api layer rules with import-linter".

---

### Task 3: Domain model and the Description normaliser

**Files:**
- Create: `packages/api/src/coolhunter_api/domain/{photo,garment,description,listing,match}.py`, `packages/api/tests/test_domain.py`, `packages/api/tests/test_description.py`, and `packages/api/src/coolhunter_api/platform/errors.py` with only `AppError` and `DomainRuleViolation` (Task 4 completes it)

**Interfaces (all frozen pydantic models; tuples, not lists; invalid values raise `pydantic.ValidationError`, which the rules below use validators for):**
- `photo.py`:
  - `Box(x1, y1, x2, y2: float)`; rejects `x2 <= x1` or `y2 <= y1`.
  - `Photo(content: bytes = Field(repr=False, exclude=True), media_type: str, width: int, height: int)`.
  - `Person(index: int, box: Box, score: float)`.
- `garment.py`:
  - `REGIONS = ("head", "upper", "lower", "full", "feet", "accessory")`.
  - `Association(status: Literal["assigned", "unknown", "duplicate"], person: int | None, share: float, reason: str)`; an assigned association must name a person.
  - `Garment(id: str, class_name: str, score: float, box: Box, polygon: tuple[tuple[float, float], ...], region: str, association: Association, crop_ref: str | None = None, crop_hash: str | None = None)`.
  - `Piece(Garment)` adds `split_from: str`, the parent's id; `id` must start with `split_from + "-s"`.
  - `Outfit(person: Person, garments: tuple[Garment, ...])`.
- `description.py`:
  - `MAX_DESCRIPTION_CHARS = 200`.
  - `Description(text: str)` raises `ValidationError` for empty or whitespace-only text and for more than 200 characters.
  - `shorten(text, limit) -> str`: collapse whitespace and strip. If still longer than `limit`, cut at the last space at or before `limit`; with no such space, hard-cut. The result never ends in punctuation or a space.
  - `normalise(text) -> str`, in this order: NFKC; `lower()`; replace every Unicode punctuation character (category `P*`) with a space; collapse whitespace runs to one space; strip.
- `listing.py`:
  - `Listing(title: str, price: Decimal | None, currency: str | None, merchant: str | None, thumbnail_url: str, link: str, position: int)`.
  - `Search(description: Description, gl: str, hl: str, engine: str, listings: tuple[Listing, ...])`.
- `match.py`:
  - `Match(listing: Listing, score: float, rank: int)`.
  - `GarmentResult(garment: Garment, description: Description | None, matches: tuple[Match, ...])`.
  - `PersonResult(person: Person, garments: tuple[GarmentResult, ...])`.
  - `MatchReport(people: tuple[PersonResult, ...], unassigned: tuple[GarmentResult, ...], notes: tuple[str, ...])`.

- [ ] **Step 1: Failing tests.**
  - `test_description.py`:
    - `Description`: 200 characters accepted; 201 rejected; `""` and `"   "` rejected.
    - `shorten`: text under the limit comes back unchanged (after whitespace collapse); `"red cotton shirt"` at limit 10 becomes `"red"` (never cut mid-word); a single 300-character word is hard-cut to 200.
    - `normalise` table: `"  Red  T-Shirt, Slim-Fit! "` -> `"red t shirt slim fit"`; `"ＲＥＤ　ｓｈｉｒｔ"` (full-width letters, ideographic space) -> `"red shirt"`; `"Café\tcrème"` -> `"café crème"`; `"«Bag»"` -> `"bag"`. Also idempotence: `normalise(normalise(x)) == normalise(x)` for every table input.
  - `test_domain.py`: assigning to a model field raises `ValidationError`; `repr(Photo(...))` does not contain the bytes; `Box` rejects inverted corners; `Association("assigned", None, ...)` is rejected; a `Piece` whose id lacks its parent's prefix is rejected; `Piece` is a `Garment`.
- [ ] **Step 2: Run** `uv run --locked pytest packages/api/tests/test_description.py packages/api/tests/test_domain.py -q`. Expect ImportError.
- [ ] **Step 3: Implement.** `platform/errors.py` imports nothing beyond the stdlib, so the domain stays framework-free.
- [ ] **Step 4: Verify.** Full gate green, `lint-imports` included; the total grows by the new tests.
- [ ] **Step 5: Commit** explicit paths with the message "Add the api domain model and the description normaliser".

---

### Task 4: Platform: errors, settings, logging

**Files:**
- Modify: `packages/api/src/coolhunter_api/platform/errors.py`
- Create: `packages/api/src/coolhunter_api/platform/settings.py`, `packages/api/src/coolhunter_api/platform/logging.py`, `packages/api/src/coolhunter_api/platform/clock.py`, `packages/api/tests/test_errors.py`, `packages/api/tests/test_settings.py`, `packages/api/tests/test_logging.py`

**Interfaces:**
- `errors.py` (English details):
  - Base `AppError(status=500, slug="internal-error", detail)` with a `title` property.
  - Subclasses: `DomainRuleViolation` (422), `InvalidPhoto` (422), `PhotoTooLarge` (413), `CropExpired` (410, `crop-expired`), `SearchCapExhausted` (503, `search-cap-exhausted`).
  - `UpstreamError` (502) with subclasses `DescriberFailed`, `SearchFailed` and `ThumbnailRejected` (`thumbnail-rejected`).
- `settings.py`: `Settings(BaseSettings)` with `model_config = SettingsConfigDict(env_prefix="COOLHUNTER_", env_file=None, extra="forbid")`. Fields, defaults and bounds:
  - **Models:** `segmenter_weights: Path = Path("weights/segmenter.pt")`; `person_weights: Path = Path("yolo11n-seg.pt")`; `dinov2_model_id`, `dinov2_revision`, `fashionclip_model_id`, `fashionclip_revision`. The embedder defaults are copied as string literals from the `coolhunter_core.embedders` constants, not imported, because platform must not import core.
  - **VLM:** `vlm_base_url: AnyHttpUrl = "http://127.0.0.1:8080/v1"`; `vlm_model: str = "local-vlm"`; `vlm_api_key: SecretStr | None = None`; `description_max_chars: int = 200` (1..200); `vlm_timeout_seconds: float = 30` (>0).
  - **Search:** `serpapi_key: SecretStr | None = None`; `search_gl: str = "us"` and `search_hl: str = "en"` (each two lowercase letters); `search_engine: Literal["google_shopping"] = "google_shopping"`.
  - **Caps and refinement:** `max_garments_per_photo: int = 6` (>=1); `monthly_search_cap: int = 250` (>=0; 0 disables search); `refine_top_n: int = 5` (>=1); `max_concurrency: int = 4` (1..32).
  - **TTLs:** `crop_ttl_seconds: int = 900` (1..3600; crops are pixels, so they live for minutes) and one `cache_ttl_seconds: int = 7200` (>=1) for everything derived: descriptions, searches and thumbnail embeddings.
  - **Redis:** `redis_url: RedisDsn = "redis://redis:6379/0"`.
  - **Quota and description:** `quota_db_path: Path = Path("data/quota.db")` (used by plan 2b's SQLite quota store); `describe_with_class_hint: bool = False` (off by default: the spike found the hint did not help).
  - **Thumbnails:** `thumbnail_hosts: tuple[str, ...]`, defaulting to the Google Shopping thumbnail hosts (see Risks), each a bare hostname with no scheme; `thumbnail_max_bytes: int = 2_000_000` (>0); `thumbnail_timeout_seconds: float = 5` (>0).
  - **Uploads:** `upload_max_bytes: int = 10 * 1024 * 1024` (>0); `upload_max_pixels: int = 40_000_000` (>0).
  - **Service:** `log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"`; `host: IPvAnyAddress = "127.0.0.1"`.
  - Fields are validated one at a time; no cross-field validator in 2a.
- `logging.py`: `configure_logging(level: str, stream: TextIO = sys.stdout)` writes JSON through a `redact` processor that:
  - drops the keys in `SENSITIVE_KEYS = {"photo", "image", "crop", "thumbnail", "description", "query", "content"}` and any key ending in `_key`, `_secret` or `token`;
  - replaces any `bytes`/`bytearray` value with `"<bytes>"`;
  - renders `SecretStr` values as `"**********"`.
- `clock.py`: `SystemClock.now() -> datetime`, timezone-aware UTC.

- [ ] **Step 1: Failing tests.**
  - `test_settings.py` (uses `clean_env`):
    - Defaults load with no environment, and `COOLHUNTER_MAX_GARMENTS_PER_PHOTO=3` is read.
    - Parametrised out-of-range values each raise `ValidationError`: `description_max_chars` 0 and 201; `max_garments_per_photo` 0; `monthly_search_cap` -1; `refine_top_n` 0; `max_concurrency` 0 and 33; `crop_ttl_seconds` 0 and 3601; `cache_ttl_seconds` 0; `search_gl` `"USA"`; `thumbnail_hosts` containing `"https://x"`.
    - An unknown field passed as a keyword raises.
    - With `COOLHUNTER_SERPAPI_KEY=sk-secret-123` and `COOLHUNTER_VLM_API_KEY=vk-secret-456`, neither string appears in `repr(settings)`, `str(settings)` or `settings.model_dump_json()`.
  - `test_errors.py`: status and slug of each class; subclass relations (`SearchFailed` is an `UpstreamError`); `title`.
  - `test_logging.py`:
    - Log one event to a `StringIO` with `crop=b"..."`, `description="red shirt"`, `serpapi_key="k"`, `garment_id="0"` and `blob=b"\x00"`.
    - The parsed JSON keeps `garment_id`, has `blob == "<bytes>"`, and contains none of the dropped keys or their values.
    - `SystemClock().now().tzinfo` is UTC.
- [ ] **Step 2: Run** the three files. Expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.** Full gate green. `lint-imports` still passes (application and domain do not import settings).
- [ ] **Step 5: Commit** explicit paths with the message "Add the api settings, logging and error hierarchy".

---

### Task 5: Ports and cache keys

**Files:**
- Create: `packages/api/src/coolhunter_api/application/ports.py`, `packages/api/src/coolhunter_api/application/cache_keys.py`, `packages/api/tests/test_cache_keys.py`

**Interfaces:**
- `ports.py`: `typing.Protocol` classes marked `@runtime_checkable`, with no `I` prefix. Docstrings state the errors each method raises. All I/O methods are `async`; the CPU-bound adapters in 2b use `asyncio.to_thread`.
  - `Vector = tuple[float, ...]`.
  - Port payloads, defined here as frozen pydantic models: `FoundGarment(garment: Garment, crop: bytes | None = Field(default=None, repr=False, exclude=True))` and `Finding(people: tuple[Person, ...], garments: tuple[FoundGarment, ...], notes: tuple[str, ...])`.
  - `GarmentFinder.find(photo: Photo) -> Finding`; raises `InvalidPhoto`.
  - `Describer.describe(crop: bytes, max_chars: int, class_hint: str | None) -> str`; raises `DescriberFailed`. A `None` hint means the adapter sends no label. Attribute `model_id: str`.
  - `ShoppingSearch.search(query: str, gl: str, hl: str) -> tuple[Listing, ...]`; raises `SearchFailed`. Attribute `engine: str`.
  - `ThumbnailFetcher.fetch(url: str) -> bytes`; raises `ThumbnailRejected`.
  - `Embedder.embed(images: Sequence[bytes]) -> tuple[Vector, ...]`, unit-norm vectors. Attributes `name: str` and `revision: str`.
  - `Refiner.rank(crop: Mapping[str, Vector], candidates: Sequence[tuple[Listing, Mapping[str, Vector]]], top_n: int) -> tuple[Match, ...]`. Vectors are keyed by embedder name; ranking is RRF across embedders, best first, ranks 1-based.
  - `Cache.get(key) -> str | None`; `Cache.set(key, value: str, ttl_seconds: int) -> None`.
  - `QuotaStore.reserve(period: str, wanted: int, limit: int) -> int`: atomically adds `min(wanted, max(limit - used, 0))` to the period's count and returns that granted number (0 when nothing remains; `wanted=0` returns 0). No refund. In 2b the adapter is a SQLite file through SQLAlchemy async and aiosqlite; the counter holds no photo data.
  - `CropStore.put(crop: bytes, ttl_seconds: int) -> str` returns an opaque ref; `CropStore.get(ref) -> bytes | None` returns None once the crop has expired.
  - `Clock.now() -> datetime`.
- `cache_keys.py`:
  - `SEARCH_SCHEMA_VERSION = 1`.
  - `crop_hash(crop: bytes) -> str`: sha256 hex.
  - `description_key(crop_hash, hinted: bool)` returns `"description:v1:" + ("hint" if hinted else "plain") + ":" + crop_hash`, so the with-hint and without-hint spike variants never share cache entries.
  - `search_key(description: Description, gl, hl, engine, schema=SEARCH_SCHEMA_VERSION)` returns `"search:v{schema}:"` plus the sha256 hex of `"\x1f".join([normalise(text), gl, hl, engine])`.
  - `embedding_key(url, embedder_name, revision)` returns `"embedding:{name}:{revision}:" + sha256(url)`.
  - `quota_period(now: datetime)` returns `"YYYY-MM"` for the UTC month.

- [ ] **Step 1: Failing tests** in `test_cache_keys.py`:
  - `search_key` is equal for `"Red  T-Shirt!"` and `"red t shirt"`; it changes when any of `gl`, `hl`, `engine` or the schema changes; it contains no description text (`"red" not in key`).
  - `description_key` and `crop_hash` are stable for the same bytes and change when one byte changes; `description_key` differs between `hinted=True` and `hinted=False`.
  - `embedding_key` changes with the revision and with the embedder name, and contains no URL.
  - `quota_period` for 2026-12-31T23:59Z is `2026-12`; a `+02:00` time that is already January in UTC gives `2027-01`.
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement** both modules (stdlib only).
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` passes.
- [ ] **Step 5: Commit** explicit paths with the message "Add the api ports and cache keys".

---

### Task 6: Fakes in coolhunter_api.testing

**Files:**
- Create: `packages/api/src/coolhunter_api/testing.py`, `packages/api/tests/test_testing.py`
- Modify: `packages/api/pyproject.toml`, only to re-add `coolhunter_api.testing` to contract 6 if Task 2 deferred it

**Interfaces:**
- `FakeClock(now)` with `advance(seconds)`.
- `InMemoryCache(clock)`: honours TTLs against the clock; keeps `sets` and `gets` call logs.
- `InMemoryQuotaStore()`: `reserve` is atomic under an `asyncio.Lock`, keeps `used` per period and a `calls` log.
- `InMemoryCropStore(clock)`: refs are `crop-<n>`; `get` returns None after the TTL; records each `put` TTL.
- `FakeGarmentFinder(finding: Finding | None = None, error: AppError | None = None)`; records `calls`.
- `FakeDescriber(texts: Mapping[str, str] | None = None, default="red cotton t-shirt", fail_for: set[str] = ...)`, keyed by crop hash. Raises `DescriberFailed` for hashes in `fail_for`. `model_id = "fake-vlm"`; records `calls` as (crop hash, class_hint).
- `FakeShoppingSearch(listings_by_query: Mapping[str, tuple[Listing, ...]] | None, default: tuple[Listing, ...] = (), fail_for: set[str] = ...)`. `engine = "google_shopping"`; records `calls` as (query, gl, hl).
- `FakeThumbnailFetcher(images: Mapping[str, bytes], reject: set[str] = ...)`: an unknown or rejected URL raises `ThumbnailRejected`; records `calls`.
- `FakeEmbedder(name="fake", revision="r0", dim=8)`: a deterministic unit vector derived from the sha256 of the bytes (pure Python, no numpy); `calls` counts batches and images.
- `FakeRefiner`: pure-Python cosine per embedder, RRF (k=60) across embedders, ties broken by listing position, cut to `top_n`.
- Faker helpers. Each takes a seeded `faker.Faker`; nothing is imported at module level.
  - `fake_box(fake, width, height)`, `fake_person(fake, index, width, height)`, `fake_photo(fake)`.
  - `fake_garment(fake, id, person=None, score=None, class_name=None)`.
  - `fake_finding(fake, people=2, garments_per_person=3, unassigned=1)`: garment ids `"0"`, `"1"`, ... (never containing the person index); crops are `fake.binary(64)`.
  - `fake_listing(fake, position)`: an HTTPS thumbnail on a host from the default `thumbnail_hosts`, a Decimal price, currency `USD`.

- [ ] **Step 1: Failing tests** in `test_testing.py`:
  - Every fake is an instance of its port, e.g. `isinstance(FakeDescriber(), Describer)` (the protocols are runtime-checkable).
  - `fake_finding` is identical for two `Faker` instances seeded alike; its ids are unique and match `^\d+(-s\d+)?$`.
  - `InMemoryCache` returns a value before the TTL and None after `clock.advance(ttl)`. `InMemoryQuotaStore.reserve("2026-12", 1, 3)` grants 1, 1, 1, 0; `reserve(p, 5, 3)` on a fresh period grants 3; periods are independent; 50 concurrent `reserve(p, 1, 30)` calls via `asyncio.gather` grant exactly 30 in total.
  - `InMemoryCropStore` expires crops.
  - `FakeEmbedder` vectors are unit-norm and equal for equal bytes.
  - `FakeRefiner` ranks the listing whose thumbnail equals the crop first, and returns at most `top_n` matches with ranks 1..n.
  - `coolhunter_api.testing` imports in a subprocess where `sys.modules["faker"] = None`.
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` keeps contract 6 with `coolhunter_api.testing` listed.
- [ ] **Step 5: Commit** explicit paths with the message "Add seeded fakes for every api port".

---

### Task 7: FindGarments and DescribeGarment

**Files:**
- Create: `packages/api/src/coolhunter_api/application/find_garments.py`, `packages/api/src/coolhunter_api/application/describe_garment.py`, `packages/api/tests/test_find_garments.py`, `packages/api/tests/test_describe_garment.py`

**Interfaces:**
- `FindGarments(finder: GarmentFinder, crops: CropStore, crop_ttl_seconds: int)`; `async __call__(photo) -> Found`, where `Found(outfits: tuple[Outfit, ...], unassigned: tuple[Garment, ...], notes: tuple[str, ...])`.
  - Stores each non-None crop and sets `crop_ref` and `crop_hash` with `model_copy(update=...)`.
  - A garment whose crop is None keeps `crop_ref=None` and adds the note `"garment <id>: crop unusable"`.
  - Assigned garments go to their person's outfit in finder order. Every person appears, even with no garments.
- `DescribeGarment(describer, cache, crops, max_chars: int, ttl_seconds: int, use_class_hint: bool)`; `async __call__(garment) -> Description`.
  - A cache hit on `description_key(garment.crop_hash, use_class_hint)` skips both the crop store and the describer.
  - On a miss: `crops.get(ref)` (None raises `CropExpired`), then `describer.describe(crop, max_chars, garment.class_name if use_class_hint else None)`, then `shorten(text, max_chars)`. An empty result raises `DescriberFailed`. Otherwise cache the shortened text and return the `Description`.

- [ ] **Step 1: Failing tests.**
  - FindGarments with `fake_finding`:
    - Crops are stored with the configured TTL (the crop store records it), and `crop_hash == cache_keys.crop_hash(crop)`.
    - People keep their order, and a person with no garments is still present.
    - Unassigned garments are kept separate.
    - A `None` crop gives the note and no store call.
    - A finder error propagates.
  - DescribeGarment:
    - A second call for the same crop hash hits the cache (the describer is called once).
    - With `use_class_hint=True` the describer receives the garment's class; with `False` it receives `None`; the two settings use different cache entries.
    - A 300-character VLM answer becomes a Description of at most `max_chars` (default 200), cut at a word.
    - An expired crop raises `CropExpired`.
    - A whitespace-only answer raises `DescriberFailed` and caches nothing.
    - A describer failure propagates and caches nothing.
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` passes.
- [ ] **Step 5: Commit** explicit paths with the message "Add the find-garments and describe-garment use cases".

---

### Task 8: SearchListings and RefineListings (per-photo cap)

**Files:**
- Create: `packages/api/src/coolhunter_api/application/search_listings.py`, `packages/api/src/coolhunter_api/application/refine_listings.py`, `packages/api/tests/test_search_listings.py`, `packages/api/tests/test_refine_listings.py`

**Interfaces:**
- `pick_for_search(garments: Sequence[Garment], limit: int) -> tuple[tuple[Garment, ...], tuple[Garment, ...]]` returns (chosen, skipped). Order is score descending, then id ascending. Garments without a `crop_ref` are never chosen and do not use a slot.
- `SearchListings(search: ShoppingSearch, cache, gl, hl, ttl_seconds: int)` has two methods and knows nothing about the monthly quota (`MatchOutfit` owns it):
  - `async is_cached(description) -> bool`: true when `search_key(...)` is in the cache.
  - `async __call__(description) -> Search`: a hit returns the cached listings (JSON, Decimal stored as a string); a miss calls `search.search(description.text, gl, hl)` and caches the result.
- `RefineListings(fetcher, embedders: Sequence[Embedder], refiner, cache, crops, top_n, ttl_seconds)`; `async __call__(garment, listings) -> tuple[Match, ...]`.
  - Gets the crop from the store (`CropExpired` if it is gone) and embeds it with each embedder.
  - For each listing and embedder, takes the vector from the `embedding_key(...)` cache (a JSON list of floats). Otherwise it fetches each URL once, embeds the uncached thumbnails in one batch per embedder, and caches the vectors.
  - A listing whose thumbnail raises `ThumbnailRejected` is left out. With no listings left, it returns `()`.
  - Finally calls `refiner.rank(..., top_n)`.

- [ ] **Step 1: Failing tests.**
  - `pick_for_search`: with 8 garments and limit 6, the chosen ones are the top 6 by score, ties broken by id; the other 2 are skipped, in the same order. Crop-less garments are skipped.
  - SearchListings:
    - The same description in a different case and punctuation is searched once; the second call is a cache hit.
    - `is_cached` is false before the first call, true after it, and true for the same description in a different case and punctuation.
    - Listings survive the cache round-trip unchanged, Decimal price included.
    - A search failure propagates and caches nothing.
  - RefineListings:
    - Returns at most `top_n` matches, ranked 1..n.
    - The listing whose thumbnail equals the crop bytes ranks first.
    - A second call reuses the cached vectors (fetcher and embedders are not called again for the same URLs).
    - A rejected thumbnail is dropped and the rest are still ranked; if all are rejected the result is `()`.
    - Changing the embedder `revision` misses the cache.
    - An expired crop raises `CropExpired`.
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` passes.
- [ ] **Step 5: Commit** explicit paths with the message "Add the search-listings and refine-listings use cases with the search caps".

---

### Task 9: MatchOutfit orchestration

**Files:**
- Create: `packages/api/src/coolhunter_api/application/match_outfit.py`, `packages/api/tests/test_match_outfit.py`

**Interfaces:**
- `MatchOutfit(find: FindGarments, describe: DescribeGarment, search: SearchListings, refine: RefineListings, quota: QuotaStore, clock: Clock, monthly_cap: int, max_garments: int, max_concurrency: int)`; `async __call__(photo) -> MatchReport`. Its steps mirror the design's Flow, and the later graph will mirror them node for node:
  1. Find once.
  2. `pick_for_search` over assigned and unassigned garments together.
  3. Describe every chosen garment under an `asyncio.Semaphore(max_concurrency)` with `asyncio.gather`.
  4. Misses: the described garments whose description is not `search.is_cached`, in chosen order (score descending). `granted = await quota.reserve(quota_period(clock.now()), len(misses), monthly_cap)`. If there are misses and `granted == 0`, raise `SearchCapExhausted`. Otherwise the first `granted` misses and every cache hit are searched; the other misses become notes. This is a barrier after step 3, which costs some latency but makes the choice of garments deterministic and charges nothing for cache hits.
  5. Search then refine each searchable garment under the same semaphore.
- Error handling:
  - Any `AppError` other than `SearchCapExhausted` becomes the note `"garment <id>: <slug>"`. That garment keeps whatever it already got (its description if described, and empty matches).
  - `SearchCapExhausted` is raised only in step 4, before any search runs; nothing is half done.
  - A garment whose search later fails keeps its reservation (failed searches count; no refund).
  - Exceptions that are not `AppError` propagate; bugs do not become notes.
- Skipped garments appear with no description and empty matches, plus the note `"garment <id> not searched: at most <n> garments are searched per photo"`.
- Output order follows `Found`, not completion order. Notes never contain description text.

- [ ] **Step 1: Failing tests**, all with fakes and a seeded `fake_finding` of 2 people and 8 garments:
  - `max_garments=6` gives 6 described and searched garments and 2 skipped notes, with every person present.
  - A describer failure for one garment gives one note, and the other garments still have matches.
  - A thumbnail-only failure gives fewer matches but no note.
  - Quota, with a `FakeClock` and `InMemoryQuotaStore`: `monthly_cap=2` and 4 distinct misses searches the 2 highest-scoring garments, with 2 notes `"garment <id> not searched: monthly search cap reached"` and every person present; cache hits are searched and never reserve (reserve is called with the miss count only, and not at all when every description is cached, even with `monthly_cap=0`); `monthly_cap=0` with a miss raises `SearchCapExhausted` and the fake search has no calls; the quota rolls over when the clock crosses a UTC month; a failed search still leaves the reservation in place.
  - A class hint reaches the describer: with `use_class_hint=True` the fake describer's `calls` hold the garment classes.
  - A concurrency probe (a fake describer that counts in-flight calls around `asyncio.sleep(0)`) never sees more than `max_concurrency=2`.
  - Result order matches the finding whatever the fake latencies.
  - A person with zero garments is in `people`.
  - The `MatchReport` contains no bytes anywhere (walk the models, and check `model_dump()` and `repr`).
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` passes.
- [ ] **Step 5: Commit** explicit paths with the message "Add the match-outfit use case".

---

### Task 10: Container wiring

**Files:**
- Create: `packages/api/src/coolhunter_api/platform/container.py`, `packages/api/src/coolhunter_api/infrastructure/container.py`, `packages/api/src/coolhunter_api/container.py`, `packages/api/tests/test_container.py`
- Modify: `packages/api/pyproject.toml`: layers become `["entrypoints", "container", "infrastructure", "application", "domain"]`, and contracts 2, 3 and 6 add `coolhunter_api.container` where relevant (domain and application must not import it).
- Modify: `packages/api/tests/test_architecture.py`: new plant `application_imports_container` (`from coolhunter_api import container`).

**Interfaces:**
- `PlatformContainer`: `settings = providers.Singleton(Settings)`, `clock = providers.Singleton(SystemClock)`.
- `AdaptersContainer` (infrastructure): one `providers.Dependency(instance_of=...)` per port: `finder`, `describer`, `shopping_search`, `thumbnail_fetcher`, `embedders` (a `Dependency` holding a sequence), `refiner`, `cache`, `crop_store`, `quota_store`. Plan 2b replaces these with the real adapters.
- `ApplicationContainer` (the root container):
  - `platform = providers.Container(PlatformContainer)` and `adapters = providers.Container(AdaptersContainer)`.
  - Factories `find_garments`, `describe_garment`, `search_listings`, `refine_listings` and `match_outfit`, each given the clock and plain values via `platform.settings.provided.<field>`: `crop_ttl_seconds`, `description_max_chars`, `cache_ttl_seconds`, `describe_with_class_hint`, `search_gl`, `search_hl`, `refine_top_n`, `max_garments_per_photo`, `max_concurrency`; `match_outfit` also takes the quota store, the clock and `monthly_search_cap`, and `search_listings` takes no quota.

- [ ] **Step 1: Failing tests** (with `clean_env`):
  - Override `platform.settings` with `Settings(_env_file=None, max_garments_per_photo=2)` and every adapter with a fake. `container.match_outfit()` on `fake_photo` returns a `MatchReport` with 2 searched garments.
  - Resolving `match_outfit` with no adapter overrides raises `dependency_injector.errors.Error`.
  - `find_garments()` stores crops with `crop_ttl_seconds` from the overridden settings (the crop store records it).
  - Two resolutions of `match_outfit` share the same settings singleton.
- [ ] **Step 2: Run.** Expect ImportError.
- [ ] **Step 3: Implement**, then update the contracts and add the new plant.
- [ ] **Step 4: Verify.** Full gate green; `lint-imports` reports every contract kept; the architecture test now includes the container plant.
- [ ] **Step 5: Commit** explicit paths with the message "Wire the api use cases in a dependency-injector container".

---

### Task 11: Catalog-free garment finder in core (behaviour-preserving)

**Files:**
- Create: `packages/core/src/coolhunter_core/garments.py`, `packages/core/tests/test_garments.py`, `packages/core/tests/outfit_golden_person_first.json`
- Modify: `packages/core/src/coolhunter_core/matcher.py`; `packages/core/tests/test_outfit_matcher.py`, only to add the person_first golden test (no existing assertion changes)

**Interfaces:**
- `coolhunter_core.garments`:
  - `mask_box(mask)`, moved from `matcher`. `matcher` imports it, so `coolhunter_core.matcher.mask_box` keeps working.
  - `group_paired(entries)`, moved. `OutfitMatcher.group_paired` stays as a staticmethod that delegates to it.
  - `OutfitFinder(segmenter, person_model, conf=0.3, proximity=True, strategy="whole", style="masked")` with `find(photo_path)`, which returns:
    - `"people"`: `[{"index", "box", "score", "mask"}]`;
    - `"garments"`: `[{"id", "class", "score", "box", "mask", "region", "association", "crop"}]`, where `crop` is a PIL image or None, plus `"split_from"`, `"instances"` and `"instance_boxes"` when they apply;
    - `"notes"`: a list of strings.
  - Garments come one per shown group, in the order `OutfitMatcher` uses today. Unknown and duplicate garments are included; callers split them by `association["status"]`.
  - `garments.py` imports only `association`, `person_first`, `people` and `segmentation`; never `index`, `catalog`, `fusion` or `faiss`.
- `OutfitMatcher.match` is rewritten as: `OutfitFinder.find`; then `self.matcher.retrieve` on the found garments (same `{"our_class", "score", "mask"}` queries, same order); then the existing output assembly with the same keys. Garment `mask` and `crop` and the person `mask` never appear in its output. The constructor, `from_paths`, `strategy` validation and errors are unchanged.

- [ ] **Step 1: Record the second golden BEFORE changing any code.**
  - Add `test_person_first_output_is_unchanged` to `test_outfit_matcher.py`. Build it like `test_person_first_segments_each_person_crop_and_groups_by_person` but with `k=2`, normalise with the existing `normalised` helper, and compare with `outfit_golden_person_first.json`.
  - Generate that file from the current, unmodified code by writing the normalised output once with `json.dumps(..., sort_keys=True)`.
  - Run `uv run --locked pytest packages/core/tests/test_outfit_matcher.py -q`: all pass.
- [ ] **Step 2: Failing tests** in `test_garments.py`, reusing `BoxSegmenter`, `FakePersonModel` and `rect_masks` from `coolhunter_core.testing` and the `OutfitMatcherTest` fixtures:
  - For the whole strategy, `OutfitFinder` returns the same ids, classes, boxes, associations, regions and `instances` as the golden.
  - It gives a PIL crop for usable masks and None for a mask under 32 px.
  - A person with no garments is listed, and the no-person note is present.
  - Subprocess test: `python -c "import sys, coolhunter_core.garments; assert 'coolhunter_core.index' not in sys.modules and 'faiss' not in sys.modules and 'coolhunter_core.catalog' not in sys.modules"` exits 0.
- [ ] **Step 3: Run** `uv run --locked pytest packages/core/tests/test_garments.py -q`. Expect ImportError.
- [ ] **Step 4: Extract.** Move `mask_box` and `group_paired`, write `OutfitFinder`, and rebuild `OutfitMatcher.match` on top of it.
- [ ] **Step 5: Verify.**
  - Both goldens and every existing core and root test pass unchanged. `git diff packages/core/tests/test_outfit_matcher.py` shows only the added golden test. Full gate green.
  - A verifier can confirm that the new golden predates the refactor:
    1. `git worktree add $SCRATCH/wt HEAD` (before committing; after committing, use the parent commit).
    2. Copy the new test and JSON into the worktree.
    3. Run `uv run --locked --directory $SCRATCH/wt pytest packages/core/tests/test_outfit_matcher.py -k person_first_output`.
    4. `git worktree remove $SCRATCH/wt`.
  - Optional, only if local weights and OCEANS photos exist: run `just embedder-match --photo <photo> --outfit` for both strategies before and after the change, saving to the scratchpad, and `diff` the JSON. The outputs must be identical.
- [ ] **Step 6: Commit** `git add packages/core/src/coolhunter_core/garments.py packages/core/src/coolhunter_core/matcher.py packages/core/tests/test_garments.py packages/core/tests/test_outfit_matcher.py packages/core/tests/outfit_golden_person_first.json` with the message "Extract a catalog-free garment finder from the outfit matcher".

---

## Risks and open questions

- **Path versus in-memory input.** `person_masks`, `segment_photo` and `segmenter_queries` take a photo path, but the design wants in-memory pixels and nothing on disk. Task 11 keeps the path signature to preserve outputs. Plan 2b must either make these functions accept a PIL image (and prove the goldens still pass) or decide how `CoreGarmentFinder` feeds ultralytics without a file. This is the biggest open item for 2b.
- **import-linter edge cases.** It is unverified whether the tool accepts forbidden external modules that are not installed (`langgraph` in 2a), and whether a planted `import langgraph` is detected. Task 2 has a fallback: a strict xfail that becomes a hard test once 2b adds the dependency. Treating `coolhunter_core` as a root package makes grimp parse all of core on every run (slower, but fine).
- **Monthly cap.**
  - The counter moves out of Redis into a `QuotaStore`: 2a ships the port, the in-memory fake and the reservation logic; plan 2b adds `SqliteQuotaStore` (SQLAlchemy async over aiosqlite, one atomic upsert-returning statement). The schema, a busy timeout and sharing one file between several gunicorn workers are untested and belong to 2b.
  - Decided with the owner: reserve after description and only for cache misses, search the best-scoring garments that fit, note the rest, and return 503 only when none of the needed searches can run. Failed searches count with no refund, because SerpAPI's billing of failures is unverified.
  - The barrier between description and search adds the slowest description's latency before any search starts. If the spike shows that hurts, reserve per garment instead and accept a less deterministic choice.
- **Class hint.** `describe_with_class_hint` defaults to false (the spike found the hint did not help); cached descriptions never mix the variants.
