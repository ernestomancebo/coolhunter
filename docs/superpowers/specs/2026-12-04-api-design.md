# API design: describe, search, refine (supersedes phase 2 of the 2026-12-03 design)

Bead: coolhunter-vision-z9a. Terms follow `GLOSSARY.md`. Decisions: ADR 0001 (shared core), 0002 (description and
shopping search instead of an embedded catalog), 0003 (LangGraph as an adapter). Status: settled with the owner in a
design interview; plan 2b (adapters, graph, `POST /v1/match`) is implemented and verified live on 2026-12-05.

## Intent

A street **Photo** goes in. The service finds each **Garment**, assigns garments to **People** (the trained segmenter and
association, unchanged), has a vision-language model write a **Description** of each masked crop, runs a **Search** in
a shopping API, **refines** the returned **Listings** by thumbnail similarity to the crop, and returns per-person
**Matches**. The same use cases later become the tools of an agent.

## Goals

- `POST /v1/match`: multipart photo in, per-person JSON out (pydantic schema).
- Clean architecture: `domain`, `application`, `infrastructure`, `entrypoints`, a `platform` package for
  settings, logging and errors, dependency-injector wiring, import-linter contracts that are tested.
- LangGraph orchestrates the flow from the start; use cases hold the logic (ADR 0003).
- Light image: weights and caches in volumes, CPU torch, multi-stage build.
- Partial results: one failed garment never hides a person's outfit.

## Non-goals

- Storing uploads, crops or thumbnails on disk. Nothing from a photo is logged. The original photo is never stored
  anywhere; masked crops live in Redis for minutes (see Caching). The one local file is the search-quota counter (a number per
  month, no photo data).
- Authentication, rate limiting, public deployment. The service binds 127.0.0.1 until the SerpAPI terms are reviewed.
- A catalog, an index builder or `build-index` in the API. They stay in `coolhunter_core` for evaluation only.
- Redis vector search (considered, deferred: about 40 candidates per search gain nothing from an ANN index).
- Exporting the models to ONNX (a separate project).
- Changing segmentation, association or person-first behaviour.

## Anti-goals

- Domain or application code importing `langgraph`, `langchain`, `fastapi`, `redis`, `torch`, `numpy`, `sqlalchemy`, `aiosqlite`,
  `pydantic-settings` or `structlog`.
- Image bytes, thumbnails or descriptions in logs; image bytes in graph state or in any checkpoint.
- Hosted-model calls with OCEANS photos, ever.
- Two retry layers on one call (tenacity in adapters only).

## Settled decisions

| Topic | Decision |
| --- | --- |
| Retrieval | Search by Description (free text, 200 characters at most), then refine by thumbnail similarity. No catalog in the API. |
| Description | One free-text field written by the VLM from the masked crop. The prompt asks for garment type first, most distinctive attributes next. No fixed attribute fields. |
| VLM | OpenAI-compatible endpoint through LangChain `ChatOpenAI`; model, base URL and key are settings; local server for OCEANS evaluation, hosted for real use; a fake in tests. It sees the masked crop, nothing else (no score, box, region or person information, never the whole photo). The segmenter's predicted class is an optional hint, enabled by the setting `describe_with_class_hint` (default off, because the spike found it did not help); when on, the prompt says: detector label X (may be wrong); describe what you see, starting with the garment type. The class never feeds the search or refinement by itself. |
| Search | SerpAPI `google_shopping`; `gl` and `hl` are settings. At most 6 garments searched per photo (highest score first), plus a monthly cap, both `pydantic-settings` values. The monthly count is a SQLite file in a volume behind a `QuotaStore` port, implemented with SQLAlchemy 2 (async) over aiosqlite: one atomic upsert-returning statement per reservation, so it is safe across workers and survives restarts. A photo reserves its searches up front: if fewer than needed remain, the highest-scoring garments that fit are searched and the rest are reported in `notes[]`; only zero remaining returns 503. Cache hits cost nothing; failed searches still count (billing of failures is unverified). |
| Refinement | Embed thumbnails with DINOv2 and FashionCLIP (cached vectors reused), rank by RRF similarity to the crop, keep the top 5. In-process `numpy`/`IndexFlatIP` behind a `Refiner` port. No threshold until measured. |
| Cache and references | Redis, persistence off, compose network only. Crops 15 min (`crop_ttl`, they are pixels). Everything derived shares one `cache_ttl` of 2 h: descriptions (key: crop hash), searches (key: normalised description + `gl` + `hl` + engine + schema version) and thumbnail embeddings (key: thumbnail URL hash + embedder revision). Both TTLs are settings. |
| Thumbnails | Hotlinked to the client. Downloaded server-side only to embed them, with a guard (HTTPS, host allow-list, size and time limits, no off-host redirects) and tenacity retries (transient errors only, bounded, jittered). |
| Graph | One LangGraph graph in `entrypoints`: segment once, fan out per garment (describe, search, refine), aggregate per person. State holds ids and small values; no checkpointer; concurrency capped by a setting. |
| Retries | tenacity in the VLM, search and download adapters; none in the graph; a failed garment becomes a note. |
| Image | CPU-only torch (PyTorch CPU index, Linux), `opencv-python-headless`, multi-stage build on a slim base, weights in volumes; measure layer sizes before more work. |
| Stays internal | 127.0.0.1 only; bead for the SerpAPI terms review gates any exposure. |

## Architecture

`packages/api` (`coolhunter_api`), a member of the uv workspace beside `packages/core`:

```
domain/          frozen pydantic models: Photo, Person, Garment, Piece, Outfit, Description, Listing, Match, Search
application/     one class per use case, plus ports.py (Protocols)
infrastructure/  adapters; some wrap coolhunter_core
entrypoints/     FastAPI app, LangGraph graph, CLI, later agent tools
platform/        settings, logging, errors, container wiring
```

- **Use cases**: `FindGarments` (segment, people, association; no catalog), `DescribeGarment`, `SearchListings`,
  `RefineListings`, `MatchOutfit` (the graph's job, as a use case contract), later each exposed as an agent tool.
- **Ports** (`Protocol`, no `I` prefix): `GarmentFinder`, `Describer`, `ShoppingSearch`, `ThumbnailFetcher`,
  `Embedder`, `Refiner`, `Cache`, `CropStore`, `QuotaStore`, `Clock`.
- **Adapters**: `CoreGarmentFinder` (wraps `coolhunter_core` segmentation, people, association), `LangChainDescriber`,
  `SerpApiSearch`, `HttpThumbnailFetcher` (tenacity, guard), `CoreEmbedder` (DINOv2 and FashionCLIP from core),
  `NumpyRefiner`, `RedisCache`, `RedisCropStore`, `SqliteQuotaStore` (SQLAlchemy async engine, aiosqlite; the table model lives in `infrastructure`); fakes for all of them in `coolhunter_api.testing`.
- **Dependency rule**: import-linter contracts (layers; `domain` and `application` import none of the
  frameworks listed in the anti-goals); a test copies the tree, plants a forbidden import and asserts the contract
  breaks. The domain's models are frozen pydantic models; the API's request and response schemas are separate
  pydantic models in `entrypoints`, so the domain can change without changing the API.
- **Container**: dependency-injector declarative containers per layer, composed at the root; the graph receives use
  cases through LangGraph runtime context; tests override providers with the fakes.
- **Change needed in core**: `OutfitMatcher` mixes association with catalog retrieval. Extract a catalog-free
  garment finder (people plus associated garments plus masked crops) without changing outputs; golden files decide.
  The API must not import `coolhunter_core.index` (it sets faiss to one thread process-wide).

## Flow

1. Upload checks (JPEG, PNG or WebP; byte and pixel limits; EXIF orientation applied, metadata dropped).
2. `FindGarments` on in-memory pixels; masked crops go to the crop store by reference (15 min).
3. Take at most the configured number of garments, best score first.
4. Describe every chosen garment in parallel (cache by crop hash, else VLM, with the class hint only if `describe_with_class_hint` is on).
5. Reserve searches in the quota store for the garments whose description is not already in the search cache
   (cache hits cost nothing). The best-scoring garments that fit are searched; the rest become notes; zero remaining
   returns 503. This is a short barrier after description, which keeps the choice of garments deterministic.
6. Per searchable garment in parallel: search (cache by normalised description, else SerpAPI), refine (embed uncached
   thumbnails, rank by RRF against the crop, top 5).
   When the full description finds no listings (SerpAPI's "hasn't returned any results" answer is an empty result, not a failure),
   the search is retried once with its first two comma parts (category, colour); the retry spends one more quota unit and is cached on its own.
7. Aggregate per person; build the response; unsearched or failed garments become `notes[]`.

## Settings (`pydantic-settings`, prefix `COOLHUNTER_`)

Segmenter and person weights; embedder ids and pinned revisions; VLM base URL, model, key, description length (200),
timeout; SerpAPI key, `gl`, `hl`; `max_garments_per_photo` (6), `monthly_search_cap`, `quota_db_path`; refine `top_n` (5);
`max_concurrency`; `crop_ttl` (15 min) and `cache_ttl` (2 h, descriptions, searches and thumbnail embeddings); Redis URL; thumbnail host allow-list, size and time
limits; upload byte and pixel limits; log level; host (127.0.0.1). Secrets never appear in logs.

## Response (pydantic)

`people[]` with `person {index, box, score}` and `garments[]`: class, score, box, mask polygon, region, association
{status, share, reason}, `description`, `matches[]` {title, price, currency, merchant, thumbnail_url, link, score};
`unassigned[]`; `notes[]`; `versions` {segmenter id, embedder revisions, VLM model id, search engine}. No photo echo,
no file names. A garment with no usable listings has an empty `matches[]`. Garment ids are `<index>-s<k>` style and never
contain the person index.

## Docker and processes

Unchanged from the 2026-12-03 design (dev target uvicorn with reload, prod target gunicorn with uvicorn workers, one
`docker-compose.yml` with profiles, default one worker, `127.0.0.1` binding), plus a `redis` service
(`redis:8`, `--save "" --appendonly no`, no published port, internal network) a volume for the quota database, and the slimming steps in the table.
The API image still carries torch and the embedders because refinement runs locally.

## Quality gate: the spike

Before the graph is built around it, run about 10 crops from the owner's own photos (not OCEANS) through a VLM and the
real search, once with the predicted class given to the VLM as a hint and once without, and show a contact sheet for
each. Keep whichever variant gets more right answers in the top 5. Pass: at least 7 of 10 return the right garment type among the top 5 Matches,
judged by the owner. Below that, change the query (shorten, add a second search) before building further. The spike
needs the owner's explicit approval for a SerpAPI key and for sending crops to a hosted VLM, and uses about 20 of the
250 free searches.

## Unverified, to check during the work

- SQLite contention when several gunicorn workers share the quota file (set a busy timeout; consider WAL). On
  Python 3.14.2 `sqlalchemy[asyncio]` 2.1.10 (needs `greenlet`) with aiosqlite 0.22.1 installed, and 50 concurrent
  upserts returned 1..50 with no gaps or duplicates in a scratch check.
- Whether SerpAPI bills failed searches; whether its account API reports searches left (which could replace or
  reconcile the local counter).
- SerpAPI terms on displaying and storing results; whether a cache hit looks different; per key or account cache.
- Thumbnail expiry and hotlinking; whether the immersive-product API yields direct merchant links.
- That `langgraph` behaves on Python 3.14 beyond the smoke test (CI on 3.14 decides); that no checkpointer means
  nothing persisted (a test proves it); `json_schema` support of the chosen VLM endpoint, with a function-calling
  fallback.
- Linux image size with CPU torch; the `redis:8` image size.

## Measured (plan 2b)

- DINOv2 weights pinned to revision 4685c99dabffe5affac90bd99dbffd25801ae58d.
- Live run on the owner's M1 Max: `gemma3:12b` via Ollama, local Redis, real SerpAPI `google_shopping`.
- First request 105.9 s (2 garments described and searched, 5 matches each); identical repeat 19.7 s with the same
  descriptions and zero new searches (2 reserved in total).
- At most 6 garments are searched, but the cap is applied before descriptions are known, so fragmentary crops can
  use slots.

## Order of work

1. Spike (no commits): the 10-crop check above.
2. Plan 2a: `packages/api` skeleton, domain, ports, fakes, import-linter contracts, settings, container.
3. Plan 2b: adapters (core finder, VLM, SerpAPI, downloader, refiner, Redis), the graph, endpoints.
4. Plan 2c: Docker targets, compose with Redis, CLI client, test page, image slimming and measurement.
