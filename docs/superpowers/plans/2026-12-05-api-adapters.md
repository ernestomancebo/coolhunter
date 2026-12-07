# API adapters, graph and endpoint Implementation Plan (plan 2b)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace every fake behind the 2a ports with a real adapter, add `versions` to the report, run the use cases through a LangGraph graph, and serve `POST /v1/match`.

**Architecture:** Adapters live in `coolhunter_api/infrastructure/`, one module per port; the composition root builds them from `Settings`. The graph and the FastAPI app live in `entrypoints/`; the graph reuses `SearchBudget` (extracted from `MatchOutfit` in Task 3) so both paths pick the same garments. Tests use the fakes from `coolhunter_api.testing`, `fakeredis`, and hand-written fixtures; nothing in the test suite calls SerpAPI or a hosted model.

**Tech Stack:** Python >=3.14, FastAPI + python-multipart, LangGraph, langchain-openai (`ChatOpenAI`), httpx, tenacity, redis (asyncio), SQLAlchemy 2 async + aiosqlite, numpy, Pillow, `coolhunter_core`, fakeredis (tests).

**Spec:** `docs/superpowers/specs/2026-12-04-api-design.md`. Plan 2a (`docs/superpowers/plans/2026-12-04-api-skeleton.md`) is merged; its code is the interface this plan builds on. ADRs 0001-0004 apply.

## Global Constraints

- Layers `domain`, `application`, `infrastructure`, `entrypoints`, `platform`, root `container`; the 7 import-linter contracts in `packages/api/pyproject.toml` must stay kept (`uv run --locked lint-imports` from `packages/api`). New root modules must live inside `entrypoints` or be added to a contract's `source_modules`. Contract 2's forbidden list is extended in Task 4 only if a new framework needs it.
- Domain and application import no framework. Adapters translate every outside failure to an `AppError` subclass; messages carry no descriptions, URLs, keys or image data.
- tenacity only in adapters (describer, search, thumbnail fetcher): transient errors only, bounded attempts, jittered wait. No retries in the graph or use cases.
- Local servers bind `127.0.0.1`. Never print, log or store the SerpAPI key (`SecretStr`). Nothing from a photo is logged.
- Never `uv pip install` into the project `.venv`. Add dependencies with `uv add --package coolhunter-api <pkg>` and verify with `uv sync --locked` and `uv lock --check`.
- Commits: plain imperative subject, no `Co-Authored-By`, no session id, no mention of Claude, AI, agents or automation. Explicit pathspecs. Never stage `.env.example`, `AGENTS.md`, `docs/agents/`, `.beads/metadata.json`, `README.md`. Never commit images, anything under `ml/datasets/` or `runs/`, `*.pt`.
- OCEANS (numbered) photos: never sent to the VLM or SerpAPI. The only photos for live runs are `ml/datasets/oceans-snaps/images/ern-demo/demo-01.png` and `demo-02.png`.
- Hand-written SerpAPI fixtures only; real SerpAPI output is never committed (bead `coolhunter-vision-423`).
- Test-first in every task. Full suite from the repo root: `uv run --locked pytest -q`. Ruff: `uv run --locked ruff check . && uv run --locked ruff format --check .`.
- VLM: Gemma 3 12B through Ollama's OpenAI-compatible endpoint (`http://127.0.0.1:11434/v1`), class hint off, schema `{visibility: clear|partial|unclear, description <=200}`.

## Review Focus

- A photo with zero detected garments returns 200 with empty people and a note, not an error.
- A VLM answer that is not valid JSON (preamble, fences, bare text) still yields a description or a `describer-failed` note, never a 500.
- A thumbnail URL on an allowed host that redirects off-host, or returns a non-image or oversize body, becomes a note for that garment only.
- Redis down: caches read as misses and writes are dropped; crop store failures surface as a note ("crop unusable"), the request still returns.
- Two concurrent photos near the monthly cap never reserve more than the cap in total.
- An upload that is not an image, is too many bytes or too many pixels, or has EXIF orientation is rejected or normalised before any model runs.
- Response JSON never contains photo bytes, file names, or the SerpAPI key.

---

## File Structure

```
packages/core/src/coolhunter_core/garments.py, people.py, person_first.py   modify: accept a PIL image as well as a path (Task 1)
packages/api/src/coolhunter_api/
  domain/match.py                      modify: Versions, MatchReport.versions (Task 2)
  application/ports.py                 modify: Described, Describer.describe return, version ids (Task 2)
  application/search_budget.py         create: SearchBudget (Task 3)
  application/match_outfit.py          modify: use SearchBudget, fill versions (Tasks 2, 3)
  infrastructure/errors.py             create: translate_* helpers (Task 4)
  infrastructure/core_finder.py        create: CoreGarmentFinder (Task 4)
  infrastructure/describer.py          create: LangChainDescriber, prompt, schema (Task 5)
  infrastructure/serpapi.py            create: SerpApiSearch (Task 6)
  infrastructure/thumbnails.py         create: HttpThumbnailFetcher (Task 7)
  infrastructure/embedders.py          create: CoreEmbedder (Task 8)
  infrastructure/refiner.py            create: NumpyRefiner (Task 8)
  infrastructure/redis_stores.py       create: RedisCache, RedisCropStore (Task 9)
  infrastructure/quota.py              create: SqliteQuotaStore (Task 10)
  infrastructure/container.py          modify: real providers (Task 11)
  entrypoints/graph.py                 create: build_graph (Task 12)
  entrypoints/schemas.py, api.py, main.py   create: response schemas, FastAPI app (Task 13)
packages/api/tests/                    one test module per new module
```

---

### Task 1: Core finder accepts in-memory pixels

**Files:**
- Modify: `packages/core/src/coolhunter_core/garments.py`, `people.py`, `person_first.py`
- Test: `packages/core/tests/test_garments.py`

**Interfaces:**
- Produces: `OutfitFinder.find(photo)` where `photo` is a path (`str`/`Path`) or a `PIL.Image.Image`; the output dict is unchanged. `people.predict(model, source, ...)` and the segmenter calls pass a PIL image straight to ultralytics.

- [ ] **Step 1: Failing test** `test_find_accepts_a_pil_image_and_a_path_alike`: build the finder over the repo's fake models in `coolhunter_core.testing` (same ones `test_garments.py` already uses), call `find(path)` and `find(Image.open(path).convert("RGB"))`, assert the two results are equal field by field (`id`, `class`, `score`, `box`, `region`, `association`, mask arrays, crop sizes).
- [ ] **Step 2: Run** `uv run --locked pytest packages/core/tests/test_garments.py -q`; expect the new test to fail.
- [ ] **Step 3: Implement.** In `OutfitFinder.find`, open the image only when `photo` is a path; otherwise `photo.convert("RGB")`. Where `people.predict`, `person_masks`, `detect` and `person_first` call `str(path)` or read the file, pass the object through when it is not a path. No behaviour change for paths.
- [ ] **Step 4: Run** the core suite: `uv run --locked pytest packages/core -q`. All pass, including both golden tests unchanged (the golden JSON files must not be edited).
- [ ] **Step 5: Commit** `git add packages/core/src/coolhunter_core/garments.py packages/core/src/coolhunter_core/people.py packages/core/src/coolhunter_core/person_first.py packages/core/tests/test_garments.py && git commit -m "Let the garment finder read an in-memory image"`

---

### Task 2: Versions in the report and a Describer that reports visibility

**Files:**
- Modify: `domain/match.py`, `application/ports.py`, `application/describe_garment.py`, `application/match_outfit.py`, `testing.py`, `platform/errors.py`, container wiring in `container.py`
- Test: `tests/test_describe_garment.py`, `tests/test_match_outfit.py`, `tests/test_domain_match.py`

**Interfaces:**
- Produces in `domain/match.py`: `class Versions(BaseModel)` frozen, `extra="forbid"`, fields `segmenter: str`, `embedders: tuple[tuple[str, str], ...]` (name, revision pairs), `vlm_model: str`, `search_engine: str`; `MatchReport.versions: Versions`.
- Produces in `ports.py`: `class Described(BaseModel)` with `text: str`, `visibility: Literal["clear","partial","unclear"]`; `Describer.describe(crop, max_chars, class_hint) -> Described`; `GarmentFinder.version: str` (attribute).
- Produces in `errors.py`: `class CropFragmentary(AppError)`, `status = 422`, `slug = "crop-fragmentary"`.
- `DescribeGarment.__call__` raises `CropFragmentary` when `visibility != "clear"` and caches nothing for that crop; a cached description (stored only for clear crops) is returned as before.
- `MatchOutfit.__init__` gains `versions: Versions` (built by the container from settings and the adapters); the note for a `CropFragmentary` is the generic `garment <id>: crop-fragmentary`.

- [ ] **Step 1: Failing tests.** `test_partial_crop_raises_crop_fragmentary_and_is_not_cached` (fake describer returning `Described(text="black ruffle", visibility="partial")`; assert `CropFragmentary`, cache still empty); `test_clear_crop_is_cached` (second call does not hit the describer); `test_report_carries_versions`; `test_fragmentary_garment_gets_a_note_and_no_search` in `test_match_outfit.py` (assert note `"garment g1: crop-fragmentary"`, quota unused).
- [ ] **Step 2: Run** them; expect failures.
- [ ] **Step 3: Implement** the domain, port, error and use-case changes above. Update the fakes: `FakeDescriber` returns `Described(visibility="clear")` by default and accepts a per-crop override; fakes get `version`/`model_id` attributes.
- [ ] **Step 4: Run** `uv run --locked pytest packages/api -q`, ruff, `lint-imports`. All green.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api packages/api/tests && git commit -m "Report model versions and skip fragmentary crops"`

---

### Task 3: Extract SearchBudget and close the 2a carry-over items

**Files:**
- Create: `application/search_budget.py`
- Modify: `application/match_outfit.py`, `application/search_listings.py`, `application/cache_keys.py`, `platform/settings.py`, `application/ports.py`
- Test: `tests/test_search_budget.py`, `tests/test_match_outfit.py`, `tests/test_settings.py`

**Interfaces:**
- Produces: `class SearchBudget` with `__init__(self, search: SearchListings, quota: QuotaStore, clock: Clock, monthly_cap: int)` and `async def reserve(self, chosen: Sequence[Garment], descriptions: Mapping[str, Description]) -> tuple[list[Garment], dict[str, str]]`: exactly the logic of `MatchOutfit._reserve` (same notes, `SearchCapExhausted` on zero grant). `MatchOutfit` takes `budget: SearchBudget` instead of `quota`, `clock`, `monthly_cap`.
- `SearchListings.is_cached` stays; add `async def cached(self, description) -> Search | None` and have `__call__` and `is_cached` use it (one cache read per check).
- `quota_period(now)` rejects naive datetimes (`ValueError`).
- `Hostname` validator lowercases and enforces RFC 1123 labels (letters, digits, hyphen, dots, no empty label).
- Remove the unused `search_engine` setting; `ShoppingSearch.engine` is the single source.

- [ ] **Step 1: Failing tests.** Move `MatchOutfit`'s reservation tests to `test_search_budget.py` unchanged in intent (cache hits free, one unit per distinct key, partial grant notes, zero grant raises); add `test_naive_datetime_is_rejected`, `test_hostname_is_lowercased`, `test_hostname_with_empty_label_is_rejected`, `test_search_engine_setting_is_gone`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement** the extraction (pure move, then the small changes). Update `container.py` to build `SearchBudget`.
- [ ] **Step 4: Run** the api suite, ruff, `lint-imports`; the existing `test_match_outfit.py` tests pass unmodified apart from the constructor.
- [ ] **Step 5: Commit** `git add packages/api/src packages/api/tests && git commit -m "Extract the search budget and tighten settings checks"`

---

### Task 4: Dependencies, error translation and CoreGarmentFinder

**Files:**
- Modify: `packages/api/pyproject.toml` (dependencies; root `uv.lock` via `uv add`)
- Create: `infrastructure/errors.py`, `infrastructure/core_finder.py`
- Test: `tests/test_core_finder.py`

**Interfaces:**
- Dependencies to add with `uv add --package coolhunter-api`: `coolhunter-core` (workspace source), `httpx`, `tenacity`, `redis`, `fakeredis` (testing extra), `sqlalchemy[asyncio]`, `aiosqlite`, `langchain-openai`, `langgraph`, `fastapi`, `uvicorn`, `python-multipart`, `numpy`, `pillow`. Confirm `uv sync --locked` and `uv lock --check` after.
- Produces: `CoreGarmentFinder(segmenter, person_model, version: str)` implementing `GarmentFinder`; `find(photo)` decodes `photo.content` with Pillow (apply EXIF transpose, convert RGB), runs `OutfitFinder(...).find(image)` in `asyncio.to_thread`, and maps the dict to `Finding`: people to `Person`, each garment to `FoundGarment(garment=Garment(...), crop=<PNG bytes or None>)` with `crop_ref=None`, `crop_hash=None`, `class_name`, `polygon` from the mask outline (`cv2.findContours` largest contour, simplified, tuple of (x, y) floats), `region`, `Association(...)`, `Piece` when `split_from` is set. An undecodable image raises `InvalidPhoto`. `OutfitFinder` is built once in `__init__`.
- `infrastructure/errors.py`: `def to_upstream(error: Exception, cls: type[UpstreamError]) -> UpstreamError` returning `cls("")` plus `raise ... from None` semantics: the message never includes `str(error)`.

- [ ] **Step 1: Failing tests** with the core fake models (`coolhunter_core.testing`): `test_find_maps_people_and_garments`, `test_crop_is_png_bytes_and_masked_style`, `test_unusable_mask_gives_crop_none`, `test_exif_orientation_is_applied` (rotated JPEG yields the upright size), `test_garbage_bytes_raise_invalid_photo`, `test_paired_garment_keeps_instance_count_in_reason_or_is_one_garment`, `test_error_translation_hides_details` (message empty for an exception carrying a URL).
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement** as above. Wrap blocking calls in `asyncio.to_thread`.
- [ ] **Step 4: Run** api suite, ruff, `lint-imports`. If contract 2 flags a new framework, add it to the forbidden list and note it in the commit body line (plain text).
- [ ] **Step 5: Commit** `git add packages/api/pyproject.toml uv.lock packages/api/src/coolhunter_api/infrastructure packages/api/tests && git commit -m "Add the core garment finder adapter and the runtime dependencies"`

---

### Task 5: LangChainDescriber (Gemma 3 12B, structured output)

**Files:**
- Create: `infrastructure/describer.py`
- Test: `tests/test_describer.py`

**Interfaces:**
- Produces: `LangChainDescriber(base_url: str, model: str, api_key: str | None, timeout: float, chat: BaseChatModel | None = None)` implementing `Describer` (`model_id = model`). `describe(crop, max_chars, class_hint) -> Described`. A `chat` argument lets tests inject a fake chat model.
- Module constants `SYSTEM`, `USER`, `SCHEMA` (below, verbatim). With `class_hint`, append: ` The detector labelled this item "<hint>"; the label may be wrong. Describe what you see, starting with the garment type.` Without it, send no label.
- Image is sent as a base64 `image_url` data URL in a `HumanMessage` content list. Structured output via `chat.with_structured_output(SCHEMA, method="json_schema")`; on `OutputParserException` or a non-dict result fall back to the raw text: strip code fences and a leading preamble line ending in `:`, take the first non-empty line, `visibility="clear"` (a fallback never hides a fragment: if the fallback was used, return `visibility="partial"`).
- Retries: tenacity `retry_if_exception_type((httpx.TransportError, openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError))`, `stop_after_attempt(3)`, `wait_exponential_jitter(initial=0.5, max=4)`; the final failure raises `DescriberFailed("")`. Any other exception raises `DescriberFailed("")`.

Verbatim constants:

```python
SYSTEM = "You are a fashion catalogue tagger. You write one-line product descriptions that a shopper could type into a shopping search to find the same item."
USER = (
    "You will see one garment cut out of a street photo and placed on a plain grey background. Write the description in these steps. "
    "1) Identify the garment type, in plain shopper words (for example: denim jacket, baseball cap, ankle boots). "
    "2) Note the main colour and any second colour. "
    "3) Note any visible pattern, graphic or legible text. "
    "4) Note the material only if it is clearly visible. "
    "5) Note fit or length and distinctive details such as pockets, buttons, zips or a hood. "
    "6) Combine them into one line of at most 180 characters: garment type first, then the details a shopper would search for most, dropping the least important ones if the line is too long. "
    "The line must work as a shopping search for the item. "
    "Rules: Never invent a brand, logo or text that is not clearly legible. Never mention the grey background, the photo, a person, or the cut-out. Never add a preamble, a label, quotation marks or markdown. Never exceed 180 characters. "
    "If you cannot tell a detail, leave it out instead of guessing. If the image shows only a small fragment of a garment, set visibility to partial and describe only what is visible; if you cannot tell what it is, set visibility to unclear."
)
SCHEMA = {
    "title": "garment_description",
    "type": "object",
    "properties": {
        "visibility": {"type": "string", "enum": ["clear", "partial", "unclear"]},
        "description": {"type": "string", "maxLength": 200},
    },
    "required": ["visibility", "description"],
}
```

- [ ] **Step 1: Failing tests** with an injected fake chat model: `test_structured_answer_maps_to_described`, `test_hint_absent_sends_no_label`, `test_hint_present_appends_the_label_sentence`, `test_image_is_a_data_url_png_or_jpeg`, `test_preamble_and_fences_are_stripped_in_fallback`, `test_fallback_is_marked_partial`, `test_transient_errors_retry_then_fail_as_describer_failed` (3 attempts, patch tenacity sleep), `test_permanent_error_does_not_retry`, `test_error_message_has_no_detail`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.** Pin the retry predicate list to exception classes that exist in the installed `openai` and `httpx`.
- [ ] **Step 4: Run** the new tests, the api suite, ruff, `lint-imports`.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api/infrastructure/describer.py packages/api/tests/test_describer.py && git commit -m "Add the LangChain describer with structured output"`

---

### Task 6: SerpApiSearch

**Files:**
- Create: `infrastructure/serpapi.py`, `packages/api/tests/fixtures/serpapi_google_shopping.json` (hand-written, 4 listings, one without a price, one with a relative `serpapi_thumbnail`-only entry)
- Test: `tests/test_serpapi.py`

**Interfaces:**
- Produces: `SerpApiSearch(api_key: SecretStr, client: httpx.AsyncClient, timeout: float, engine: str = "google_shopping")` implementing `ShoppingSearch` (`engine` attribute). `search(query, gl, hl)` GETs `https://serpapi.com/search.json` with `engine`, `q`, `gl`, `hl`, `api_key`; maps `shopping_results` to `Listing` (`price` from `extracted_price` as `Decimal(str(...))` else `None`; `currency` parsed from the `price` string symbol/ISO code else `None`; `thumbnail_url` from `thumbnail` else `serpapi_thumbnail`; `link` from `product_link` else `link`; `position` from the response). Entries missing a thumbnail or link are dropped. A body with `error` raises `SearchFailed("")`.
- Retries: tenacity on `httpx.TransportError` and HTTP 429/5xx, 3 attempts, jittered. HTTP 401/403 raise `SearchFailed("")` immediately. The API key never appears in an exception, log line or `repr`.

- [ ] **Step 1: Failing tests** with `httpx.MockTransport`: `test_maps_fixture_to_listings`, `test_missing_price_is_none`, `test_drops_entries_without_thumbnail_or_link`, `test_request_has_expected_params_and_no_key_in_error`, `test_error_body_raises_search_failed`, `test_429_then_200_retries`, `test_401_does_not_retry`, `test_repr_does_not_contain_the_key`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api/infrastructure/serpapi.py packages/api/tests/test_serpapi.py packages/api/tests/fixtures/serpapi_google_shopping.json && git commit -m "Add the SerpAPI shopping search adapter"`

---

### Task 7: HttpThumbnailFetcher with guard

**Files:**
- Create: `infrastructure/thumbnails.py`
- Test: `tests/test_thumbnails.py`

**Interfaces:**
- Produces: `HttpThumbnailFetcher(client: httpx.AsyncClient, hosts: Sequence[str], max_bytes: int, timeout: float)` implementing `ThumbnailFetcher`. Guard, all raising `ThumbnailRejected("")`: scheme must be `https`; host (lowercased, exact match) in `hosts`; no userinfo; follow redirects manually, at most 2, each target re-checked against the same rules; the body is streamed and aborted past `max_bytes`; the bytes must open as an image with Pillow (`Image.open(...).verify()`); `Content-Type` is not trusted.
- Retries: tenacity on `httpx.TransportError`, 429 and 5xx, 3 attempts, jittered; guard failures never retry.

- [ ] **Step 1: Failing tests** (`MockTransport`): `test_fetches_an_allowed_host`, `test_http_scheme_rejected`, `test_unlisted_host_rejected`, `test_userinfo_rejected`, `test_redirect_to_allowed_host_followed`, `test_redirect_off_host_rejected`, `test_oversize_body_aborted`, `test_non_image_body_rejected`, `test_transient_5xx_retries_then_succeeds`, `test_404_is_rejected_without_retry`, `test_rejection_message_is_empty`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api/infrastructure/thumbnails.py packages/api/tests/test_thumbnails.py && git commit -m "Add the guarded thumbnail fetcher"`

---

### Task 8: CoreEmbedder (pinned) and NumpyRefiner

**Files:**
- Create: `infrastructure/embedders.py`, `infrastructure/refiner.py`
- Modify: `platform/settings.py` (set `dinov2_revision` default to the pinned value), `packages/core/src/coolhunter_core/embedders.py` (let `_load_dinov2` take a revision and pass it to timm via `pretrained_cfg_overlay=dict(hf_hub_id=..., revision=...)` or the timm-supported equivalent; default unchanged for evaluation scripts)
- Test: `tests/test_embedders.py`, `tests/test_refiner.py`, `packages/core/tests/test_embedders.py`

**Interfaces:**
- Produces: `CoreEmbedder(name: str, revision: str, loader: Callable[[], coolhunter_core.embedders.Embedder])` implementing `Embedder`; `embed(images)` decodes bytes with Pillow, runs the core embedder in `asyncio.to_thread`, returns `tuple[tuple[float, ...], ...]`; the model loads lazily on the first call, under an `asyncio.Lock`. A decode failure raises `ThumbnailRejected("")`.
- `NumpyRefiner` implements `Refiner.rank(crop, candidates, top_n)`: for each embedder name in `crop`, cosine similarity (dot of unit vectors) of crop vs each candidate, ranks 1-based, fuse with RRF `sum(1/(60+rank))` (same constant as `coolhunter_core.fusion`; import nothing from core, copy the constant and note the source in a comment), sort descending, return the first `top_n` as `Match(listing, score=fused, rank=1..n)`. Candidates missing an embedder's vector are ranked only on the rest. Ties break by listing `position`.
- Find the DINOv2 revision: `uv run --locked python -c "from huggingface_hub import HfApi; print(HfApi().model_info('timm/vit_base_patch14_dinov2.lvd142m').sha)"` (network allowed); put the sha in the settings default and in the commit body.

- [ ] **Step 1: Failing tests.** Refiner: `test_best_candidate_ranks_first`, `test_rrf_fuses_two_embedders` (hand-built vectors where each embedder prefers a different candidate; fused order is the RRF one), `test_top_n_limits_and_ranks_are_one_based`, `test_candidate_missing_one_embedder`, `test_ties_break_by_position`, `test_empty_candidates`. Embedder: `test_embed_returns_unit_norm_tuples` (stub loader), `test_loads_once_under_concurrency`, `test_bad_image_bytes_rejected`. Core: `test_dinov2_loader_passes_revision` (patch timm).
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement** with numpy for the refiner.
- [ ] **Step 4: Run** tests, api and core suites, ruff, `lint-imports`.
- [ ] **Step 5: Commit** `git add packages/api/src packages/api/tests packages/core/src/coolhunter_core/embedders.py packages/core/tests/test_embedders.py && git commit -m "Add the embedder and refiner adapters and pin DINOv2"`

---

### Task 9: RedisCache and RedisCropStore

**Files:**
- Create: `infrastructure/redis_stores.py`
- Test: `tests/test_redis_stores.py`, `tests/integration/test_redis_live.py` (marker `integration`, skipped unless `COOLHUNTER_TEST_REDIS_URL` is set)

**Interfaces:**
- Produces: `RedisCache(client: redis.asyncio.Redis, prefix: str = "ch:cache:")` implementing `Cache`: `get` returns `None` and `set` drops on any `redis.RedisError` or `OSError` (logs only the exception type). `RedisCropStore(client, prefix="ch:crop:")` implementing `CropStore`: `put` stores bytes under `prefix + uuid4().hex` with `ex=ttl_seconds` and returns that key; `get` returns bytes or `None` (also `None` on `RedisError`); a failing `put` raises `UpstreamError("")`, which propagates as a 502 for the photo (`FindGarments` only notes crops that are `None`).
- Pytest: register the `integration` marker in the root `pyproject.toml` pytest options if missing; default `addopts` deselects it.

- [ ] **Step 1: Failing tests** (fakeredis): `test_cache_round_trip`, `test_cache_ttl_expires` (use `fakeredis` time control or short ttl with sleep-free `FakeServer` expiry), `test_cache_get_on_redis_error_is_a_miss`, `test_cache_set_on_redis_error_is_dropped`, `test_crop_round_trip_and_unknown_ref_is_none`, `test_crop_expires`, `test_crop_put_failure_raises_upstream_error`, `test_cache_keys_are_prefixed`. Live test: round trip against a real server.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`. Optional: `docker run --rm -d -p 127.0.0.1:6390:6379 redis:8 --save "" --appendonly no`, set `COOLHUNTER_TEST_REDIS_URL=redis://127.0.0.1:6390/0`, run the integration test, then stop the container.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api/infrastructure/redis_stores.py packages/api/tests pyproject.toml && git commit -m "Add the Redis cache and crop store"`

---

### Task 10: SqliteQuotaStore

**Files:**
- Create: `infrastructure/quota.py`
- Test: `tests/test_quota.py`

**Interfaces:**
- Produces: `SqliteQuotaStore(path: Path)` implementing `QuotaStore`; `async def start()` creates the parent directory, the async engine (`sqlite+aiosqlite:///<path>`), enables WAL and a 5 s busy timeout via an engine `connect` event, and creates table `quota(period TEXT PRIMARY KEY, used INTEGER NOT NULL)`; `async def close()` disposes the engine. `reserve(period, wanted, limit)` runs one statement: `INSERT ... ON CONFLICT(period) DO UPDATE SET used = used + min(:wanted, max(:limit - used, 0)) RETURNING used` semantics, computing `granted` as the difference; `wanted <= 0` returns 0 without touching the table; negative `limit` is treated as 0. Table model in `infrastructure` (SQLAlchemy Core is fine).
- Concurrency test from the spec: 50 concurrent `reserve(period, 1, 30)` calls grant exactly 30 in total.

- [ ] **Step 1: Failing tests:** `test_first_reserve_grants_wanted`, `test_partial_grant_at_the_limit`, `test_zero_when_exhausted`, `test_new_period_starts_at_zero`, `test_wanted_zero_grants_zero`, `test_50_concurrent_reserves_never_exceed_the_limit` (uses `tmp_path`), `test_survives_restart` (close, reopen, count persists), `test_file_holds_only_period_counts` (inspect schema: one table, two columns).
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`.
- [ ] **Step 5: Commit** `git add packages/api/src/coolhunter_api/infrastructure/quota.py packages/api/tests/test_quota.py && git commit -m "Add the SQLite search quota store"`

---

### Task 11: Wire the real adapters into the container

**Files:**
- Modify: `infrastructure/container.py`, `container.py`, `platform/settings.py` (only if a setting is missing)
- Create: `entrypoints/lifespan.py` (resource init and shutdown), `tests/test_container_real.py`
- Test: `tests/test_container.py` (existing), `tests/test_container_real.py`

**Interfaces:**
- Produces: `AdaptersContainer` gets real providers: `finder` (`CoreGarmentFinder`, models loaded lazily by a `providers.Resource`), `describer` (`LangChainDescriber`), `shopping_search` (`SerpApiSearch`, requires `serpapi_key`; when missing, raise a clear `RuntimeError("COOLHUNTER_SERPAPI_KEY is not set")` at first use), `thumbnail_fetcher`, `embedders` (`[dinov2, fashionclip]` as `CoreEmbedder`), `refiner`, `cache`, `crop_store`, `quota_store` (started in lifespan). A shared `httpx.AsyncClient` resource and a `redis.asyncio.Redis.from_url` resource. `ApplicationContainer` builds `Versions` from `finder.version`, embedder `(name, revision)` pairs, `describer.model_id`, `shopping_search.engine`.
- Tests keep overriding providers with the fakes (existing `test_container.py` stays green); `test_container_real.py` builds the real container with `Settings(...)` pointing at a `tmp_path` quota file, fakeredis, and model loaders patched to stubs, then asserts every use case resolves and `versions` is populated and secret-free.

- [ ] **Step 1: Failing tests** as above plus `test_missing_serpapi_key_fails_with_a_clear_message` and `test_versions_contains_no_secrets`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement** the providers and `entrypoints/lifespan.py` (`async def startup(container)`, `async def shutdown(container)`; closes httpx client, redis, quota engine).
- [ ] **Step 4: Run** the api suite, ruff, `lint-imports` (the container module is in contracts 2, 4, 6 as in 2a).
- [ ] **Step 5: Commit** `git add packages/api/src packages/api/tests && git commit -m "Wire the real adapters into the container"`

---

### Task 12: LangGraph graph over the use cases

**Files:**
- Create: `entrypoints/graph.py`
- Test: `tests/test_graph.py`

**Interfaces:**
- Consumes: `FindGarments`, `DescribeGarment`, `SearchListings`, `RefineListings`, `SearchBudget`, `Versions`, `max_concurrency`.
- Produces: `def build_graph(find, describe, search, refine, budget, versions, max_concurrency) -> CompiledGraph` whose `ainvoke({"photo": Photo})` returns `{"report": MatchReport}`. State (a `TypedDict`) holds ids and small values only: no image bytes (the `Photo` is dropped from state after the find node), no checkpointer. Nodes: `find` -> `describe` (fan-out over chosen garments with `Send`, results reduced by key) -> `reserve` (calls `SearchBudget.reserve`; `SearchCapExhausted` propagates) -> `search` (fan-out per distinct search key) -> `refine` (fan-out per garment) -> `report`. Per-garment failures become notes with the same wording as `MatchOutfit` (`garment <id>: <slug>` / `internal-error`). `MatchOutfit` stays as the plain-Python reference implementation.
- Parity test uses the same fakes and photo for both paths.

- [ ] **Step 1: Failing tests:** `test_graph_report_equals_match_outfit_report` (several scenarios: normal, fragmentary crop, duplicate garment, partial quota grant, describer failure for one garment), `test_zero_quota_raises_search_cap_exhausted`, `test_state_never_contains_image_bytes` (walk the final state and intermediate updates via `astream(stream_mode="values")`), `test_no_checkpointer_nothing_persisted` (compile has `checkpointer is None`; run twice, second run sees no residue), `test_concurrency_is_capped` (fake describer tracks max in-flight, never above `max_concurrency`).
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement** the graph; share the failure-to-note helper with `MatchOutfit` by moving it to `application/failure_notes.py` if it removes duplication.
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`. Confirm `langgraph` imports only under `entrypoints`.
- [ ] **Step 5: Commit** `git add packages/api/src packages/api/tests && git commit -m "Run the use cases through a LangGraph graph"`

---

### Task 13: FastAPI endpoint

**Files:**
- Create: `entrypoints/schemas.py`, `entrypoints/api.py`, `entrypoints/main.py`, `entrypoints/uploads.py`
- Test: `tests/test_api.py`, `tests/test_uploads.py`, `tests/test_schemas.py`

**Interfaces:**
- Produces: `create_app(container: ApplicationContainer | None = None) -> FastAPI`; `main.py` exposes `app = create_app()` for `uvicorn coolhunter_api.entrypoints.main:app` and honours `COOLHUNTER_HOST` (default `127.0.0.1`).
- `POST /v1/match` (multipart field `photo`) returns the pydantic response schema from the spec: `people[]` with `person {index, box, score}` and `garments[]` {id, class, score, box, polygon, region, association {status, share, reason}, description, matches[] {title, price, currency, merchant, thumbnail_url, link, score}}, `unassigned[]`, `notes[]`, `versions`. No crop refs, hashes, photo echo or file names. `GET /healthz` returns `{"status": "ok"}`.
- `uploads.py`: `async def read_photo(file: UploadFile, max_bytes, max_pixels) -> Photo`: reads at most `max_bytes + 1` (413 `PhotoTooLarge` beyond), sniffs JPEG/PNG/WebP by magic bytes (else `InvalidPhoto`), checks pixels from the header before a full decode (`PhotoTooLarge`), applies EXIF orientation, re-encodes to PNG without metadata, returns `Photo(content=..., media_type="image/png", width, height)`.
- Errors: `AppError` handler returns `application/problem+json` `{type: slug, title, status, detail: ""}` with `AppError.status`; unexpected exceptions return 500 `internal-error` with no detail. The request runs `graph.ainvoke`.

- [ ] **Step 1: Failing tests** (`httpx.ASGITransport`, container overridden with fakes): `test_match_returns_the_schema`, `test_response_has_no_crop_refs_or_bytes`, `test_non_image_upload_is_422`, `test_oversize_bytes_is_413`, `test_oversize_pixels_is_413`, `test_exif_rotation_is_applied_before_find`, `test_metadata_is_dropped` (re-encoded PNG has no EXIF), `test_cap_exhausted_is_503_problem_json`, `test_unexpected_error_is_500_without_detail`, `test_zero_garments_is_200_with_note`, `test_missing_photo_field_is_422`, `test_healthz`.
- [ ] **Step 2: Run**; expect failures.
- [ ] **Step 3: Implement.** Response schemas are separate pydantic models in `entrypoints/schemas.py` with a `from_report(report)` constructor; the domain models are not returned directly.
- [ ] **Step 4: Run** tests, api suite, ruff, `lint-imports`; also `uv run --locked python -c "import coolhunter_api.entrypoints.main"` imports clean with default settings and no env.
- [ ] **Step 5: Commit** `git add packages/api/src packages/api/tests && git commit -m "Serve POST /v1/match with upload checks"`

---

### Task 14: Live end-to-end run and bookkeeping

**Files:**
- Modify: `docs/superpowers/specs/2026-12-04-api-design.md` (status line: plan 2b done; record the pinned DINOv2 revision and measured latencies), bead notes via `bd`
- No source changes unless the run exposes a defect, which gets its own test-first fix commit.

- [ ] **Step 1: Start local services.** Ollama is running with `gemma3:12b`. Start Redis: `docker run --rm -d --name ch-redis -p 127.0.0.1:6390:6379 redis:8 --save "" --appendonly no`.
- [ ] **Step 2: Start the API** from the repo root with env: `COOLHUNTER_REDIS_URL=redis://127.0.0.1:6390/0 COOLHUNTER_VLM_BASE_URL=http://127.0.0.1:11434/v1 COOLHUNTER_VLM_MODEL=gemma3:12b COOLHUNTER_QUOTA_DB_PATH=<scratchpad>/quota.db COOLHUNTER_SERPAPI_KEY` taken from `.env` by shell expansion without echoing it; `uv run --locked uvicorn coolhunter_api.entrypoints.main:app --host 127.0.0.1 --port 8000`. Weights: the paths in settings must point at the repo's trained segmenter and `yolo11n-seg.pt`.
- [ ] **Step 3: One request** with `ml/datasets/oceans-snaps/images/ern-demo/demo-01.png` (owner's image, allowed): `curl -s -F photo=@<path> 127.0.0.1:8000/v1/match`. Expect 200, a person with garments, descriptions, up to 5 matches each, `versions` filled, and quota used 2-6. Do not print the key. Save the JSON in the scratchpad, never in the repo.
- [ ] **Step 4: Repeat the same request** and confirm no new quota is used (cache hits) by reading the sqlite count.
- [ ] **Step 5: Stop** the API and `docker stop ch-redis`. Update the spec status and the beads (`bd update coolhunter-vision-z9a ...` note on progress; leave 423 open). Commit `git add docs/superpowers/specs/2026-12-04-api-design.md && git commit -m "Record the live run and the pinned embedder revision"`.

---

## Self-review

- **Spec coverage:** adapters for all ten ports (Tasks 4-10), versions (2), partial-result notes (2, 12), quota atomicity (10), thumbnail guard (7), graph with no checkpointer and no bytes in state (12), upload checks and problem responses (13), 127.0.0.1 and secrets (Global Constraints, 6, 11), live check (14). Plan 2c items (Docker, CLI, test page, slimming) are outside this plan.
- **Carry-over from the 2a review:** `versions` (2), `search_engine` vs `engine` (3), error translation (4-8), root modules inside `entrypoints` (13), hostname validator (3), `is_cached` check-then-use (3), `quota_period` naive datetime (3), thumbnail hosts (default list verified in 2a), dinov2 pin (8), build `OutfitFinder` once (4). Left for later: serial `is_cached` awaits, `redact` annotation, semaphore tests in search/refine phases (covered for the whole flow by Task 12's concurrency test).
- **Type consistency:** `Described`, `Versions`, `SearchBudget.reserve`, `CoreEmbedder(name, revision, loader)`, `Refiner.rank(crop, candidates, top_n)` are used with the same names across Tasks 2, 3, 8, 11, 12.
