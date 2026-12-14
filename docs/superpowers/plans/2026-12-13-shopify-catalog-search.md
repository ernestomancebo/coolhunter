# Shopify Catalog Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The live shopper answers "find me X" and "show more / under 50" with up to 6 Shopify Global Catalog product cards. Each search applies the person's size, budget, colours and ships-to country.

**Architecture:**
- A `CatalogSearch` port, with our own thin MCP JSON-RPC client for Shopify behind it, wrapped by a 5-minute cache: a shared Redis when `COOLHUNTER_CATALOG_REDIS_URL` is set, in-process otherwise.
- A pure `FindProducts` use case builds the filters and ranks the results.
- A `finder` node in the routed graph takes `find`/`revise` while `catalog_enabled` is on.
- Messages keep only ids, in a `data-products` part. The web app fetches the cards through `GET /v1/products`.

**Tech Stack:** Python 3.14, Pydantic, httpx, redis-py (asyncio), LangGraph, FastAPI, pytest/respx/fakeredis; Next.js, assistant-ui, vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-shopify-catalog-search-design.md`

## Global Constraints

- **No standing store of Shopify product data.** Message parts hold only `query`, `filters`, `cursor` and `items: [{product_id, variant_id}]`. Product details live only in the catalog cache, keyed by `(country, product_id)`, for at most 5 minutes: in the shared Redis (every write carries `EX 300`, the instance has persistence off) or, with no Redis URL, in process memory.
- **The reply text never names a price, shop or item.** It is built in code from the phrasebook.
- **Endpoint and tools:** `https://catalog.shopify.com/api/ucp/mcp`, JSON-RPC 2.0 `tools/call` with `search_catalog` and `lookup_catalog`. Arguments are `{"meta": {"ucp-agent": {"profile": <url>}}, "catalog": {...}}`.
- **Token:** `POST https://api.shopify.com/auth/access_token` with `{client_id, client_secret, grant_type: "client_credentials"}`, sent as `Authorization: Bearer`, cached and refreshed after 55 min. With no key configured, no header is sent.
- **Prices** are minor-unit integers on the wire and `Decimal` in the domain.
- **Per-turn limits:** at most one catalog call per turn, 8 s timeout, no retry inside a turn. Results: search limit 24, 6 shown, at most 24 ids per `/v1/products` request.
- **Settings and env:** `catalog_enabled` (default `False`), `shopify_catalog_url`, `shopify_agent_profile_url`, `shopify_api_key` and `shopify_client_secret` (`SecretStr | None`). The env names are `COOLHUNTER_SHOPIFY_API_KEY` and `COOLHUNTER_SHOPIFY_CLIENT_SECRET`.
- **Agent profile** capabilities: `dev.ucp.shopping.catalog.search`, `dev.ucp.shopping.catalog.lookup`, `dev.shopify.catalog.global`.
- **Logs:** Logfire spans and logs for catalog calls carry counts, latency and error code only; never a title, price, URL or query text.
- **Fixtures:** hand-written with fake ids (`gid://shopify/p/test-1`) and fake titles. Never commit a recorded Shopify response.
- **Commits:** plain messages with no attribution trailer. Stage only the files named in the task.

## Review Focus

1. **Shopify returns `messages` with `not_found` or an error instead of products.** The lookup gives `Gone` for that ref and the search returns an empty page; neither raises. Task 2 tests it.
2. **A revise with no earlier search in the conversation.** It runs as a fresh find with the revise's words. Task 6 tests it.
3. **A message that states a budget in another currency than the country's**, for example "under 80 GBP" while ships-to is US. The price filter is sent with that currency in `context.currency` and the reply names the currency. Task 5 tests it.
4. **A cursor that Shopify no longer accepts** on "show more". The finder runs the search again without the cursor and says these are fresh results. Task 6 tests it.
5. **`/v1/products` with ids from another user's conversation.** Ids are public catalog ids, so the endpoint takes only syntactically valid `gid://shopify/p/…` ids (at most 24, otherwise 422). Task 7 tests it.

---

### Task 1: Catalog domain types, port and fake

**Files:**
- Create: `packages/api/src/coolhunter_api/domain/catalog.py`
- Modify: `packages/api/src/coolhunter_api/application/ports.py` (add `CatalogSearch`)
- Modify: `packages/api/src/coolhunter_api/testing.py` (add `FakeCatalog`)
- Test: `packages/api/tests/test_catalog_domain.py`

**Interfaces:**
- Produces, all frozen `extra="forbid"` Pydantic models:
  - `CatalogFilters(country: str, max_price: Decimal | None = None, currency: str | None = None, sizes: tuple[str, ...] = (), colours: tuple[str, ...] = (), gender: Literal["Female","Male","Unisex"] | None = None)`. `country` must match `^[A-Z]{2}$`.
  - `CatalogVariant(id: str, title: str, price: Decimal, currency: str, available: bool, seller: str, url: str, options: Mapping[str, str])`.
  - `CatalogProduct(id: str, title: str, image_url: str | None, variants: tuple[CatalogVariant, ...])`.
  - `CatalogPage(products: tuple[CatalogProduct, ...], cursor: str | None)`.
  - `ProductRef(product_id: str, variant_id: str | None)`.
  - `Gone(ref: ProductRef)`.
  - `PRODUCT_ID = re.compile(r"^gid://shopify/p/[A-Za-z0-9_-]{1,64}$")`.
- Produces: the `CatalogSearch` Protocol with two methods:
  - `async search(self, query: str, filters: CatalogFilters, cursor: str | None = None) -> CatalogPage`
  - `async lookup(self, refs: Sequence[ProductRef], country: str) -> tuple[CatalogProduct | Gone, ...]`

  Both raise `UpstreamError` on transport failure and `CatalogBusy` (Task 2) on rate limit or timeout.
- Produces: `FakeCatalog(pages: Sequence[CatalogPage] = (), known: Mapping[str, CatalogProduct] = {})`. It records `searches: list[tuple[str, CatalogFilters, str | None]]` and `lookups: list[tuple[ProductRef, ...]]`.

- [ ] **Step 1: Write failing tests:**
  - `test_filters_reject_bad_country` (`CatalogFilters(country="usa")` raises `ValidationError`);
  - `test_product_id_pattern` (`gid://shopify/p/abc` matches; `https://x` and `gid://shopify/Product/1` don't);
  - `test_fake_catalog_records_and_answers` (a search returns the first page; a lookup of an unknown id returns `Gone`).
- [ ] **Step 2: Run** `uv run pytest packages/api/tests/test_catalog_domain.py -q`. Expected: FAIL (import error).
- [ ] **Step 3: Implement** the types, the Protocol (as `@runtime_checkable` beside `ShoppingSearch`) and `FakeCatalog`.
- [ ] **Step 4: Run** the same test plus `uv run lint-imports`. Expected: PASS, and contracts kept.
- [ ] **Step 5: Commit** `feat: add catalog types and the CatalogSearch port`

### Task 2: Shopify MCP client, settings and agent profile

**Files:**
- Create: `packages/api/src/coolhunter_api/infrastructure/shopify_catalog.py`
- Create: `apps/web/public/.well-known/ucp/profile.json`
- Modify: `packages/api/src/coolhunter_api/platform/settings.py`
- Modify: `packages/api/src/coolhunter_api/platform/errors.py` (add `CatalogBusy`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/container.py` (provider `catalog`, shopper adapters)
- Modify: `shopper.just` (recipe `smoke-catalog`)
- Test: `packages/api/tests/test_shopify_catalog.py`, `packages/api/tests/test_settings.py`, `apps/web/tests/ucp-profile.test.ts`

**Interfaces:**
- Consumes: Task 1 types.
- Produces: `ShopifyCatalog(client: httpx.AsyncClient, url: str, profile_url: str, token: ShopifyToken | None, timeout: float = 8.0)`. It implements `CatalogSearch` and adds `async check_tools(self) -> None`. That method calls `tools/list` and raises `RuntimeError` naming any missing tool among `search_catalog` and `lookup_catalog`, or a missing `catalog` or `meta` property.
- Produces: `ShopifyToken(client: httpx.AsyncClient, api_key: str, secret: str, clock: Clock)` with `async bearer(self) -> str`. It caches the token and fetches again 55 min after the last fetch.
- Produces: `CatalogBusy(AppError)`, with status 503 and slug `catalog-busy`.

**Request and response mapping:**
- **Search request:**
  - `catalog.query`; `catalog.pagination = {"limit": 24, "cursor": cursor}`, with the cursor key left out when it is None.
  - `filters`: `ships_to: {"country": f.country}` and `available: true`; `price: {"max": int(max_price * 100)}` when `max_price` is set.
  - `attributes`: one entry each for `Size` (from `sizes`), `Color` (from `colours`) and `Target gender` (from `gender`), each only when non-empty.
  - `context.currency` when `currency` is set.
- **Search response:**
  - `result.structuredContent.products[]` → `CatalogProduct`: `image_url` is `media[0].url` or None.
  - Each variant: price is `Decimal(amount) / 100`; `available` is `availability.available`; `seller` is `seller.name`; options are `{name: label}`.
  - `pagination.cursor` is kept only when `has_next_page`.
- **Lookup request:** `catalog.ids` holds `variant_id or product_id` per ref, plus `filters.ships_to`. In the response, products are matched back to refs by product id or variant id. Any ref left unmatched, including one listed under a `not_found` message, becomes `Gone(ref)`. The tuple keeps the order of the refs.
- **Errors:**
  - HTTP 429, a JSON-RPC error whose message contains "rate", or an `httpx.TimeoutException` → `CatalogBusy`;
  - any other non-200 or JSON-RPC `error` → `UpstreamError`;
  - a result with no `structuredContent` → an empty page.
- **Logging:** one `logfire.span("catalog {tool}")` per call, with attributes `tool`, `count`, `status` only.

- [ ] **Step 1: Write failing tests** with respx and hand-written fixtures:
  - `test_search_sends_meta_filters_and_limit`: asserts the request JSON matches the shape above. `max_price=Decimal("80")` gives `"max": 8000`, and `sizes=("M",)` gives `{"name": "Size", "values": ["M"]}`.
  - `test_search_maps_products_and_cursor`;
  - `test_search_without_next_page_has_no_cursor`;
  - `test_lookup_marks_missing_as_gone_in_order` (Review Focus 1);
  - `test_rate_limit_and_timeout_raise_catalog_busy`;
  - `test_rpc_error_raises_upstream`;
  - `test_token_sent_and_refreshed_after_55_minutes`, using a fake clock;
  - `test_no_key_sends_no_authorization`;
  - `test_check_tools_names_missing_tool`;
  - `test_spans_carry_no_product_fields`: capture logfire spans and assert the attribute keys are a subset of `{"tool","count","status"}`.
- [ ] **Step 2: Write failing settings tests:**
  - `test_catalog_settings_defaults`: `catalog_enabled is False`; `shopify_catalog_url == "https://catalog.shopify.com/api/ucp/mcp"`; `shopify_agent_profile_url == "https://www.coolhunter.app/.well-known/ucp/profile.json"`.
  - `test_shopify_secrets_are_secret` (repr hides them).
- [ ] **Step 3: Write a failing web test** `ucp-profile.test.ts`. It reads `public/.well-known/ucp/profile.json` and checks that it declares the three capabilities, each at version `2026-08-25`. Model the JSON on Shopify's `valid-with-capabilities.json` example, keeping only those three capabilities.
- [ ] **Step 4: Run** `uv run pytest packages/api/tests/test_shopify_catalog.py packages/api/tests/test_settings.py -q` and `pnpm -C apps/web test ucp-profile`. Expected: FAIL.
- [ ] **Step 5: Implement.**
  - The adapter, settings, error and profile JSON.
  - The container's `catalog` Singleton builds `ShopifyCatalog`, with `ShopifyToken` only when both secrets are set.
  - `shopper.just smoke-catalog` runs `python -m coolhunter_api.entrypoints.cli smoke-catalog`. That is a new CLI subcommand: it calls `check_tools`, one search ("white linen shirt", US) and one lookup of the first result, and prints only `tools ok`, `products N` and `lookup N`.
- [ ] **Step 6: Run** the tests again plus `uv run lint-imports`. Expected: PASS.
- [ ] **Step 7: Live check** (owner's key, free): `set -a && . ./.env && set +a && just shopper smoke-catalog`. Expected: `tools ok`, `products 24`, `lookup 1`. If the keyless profile URL is not deployed yet, run with `COOLHUNTER_SHOPIFY_AGENT_PROFILE_URL=https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/valid-with-capabilities.json`.
- [ ] **Step 8: Commit** `feat: search the Shopify Global Catalog over its MCP endpoint`

### Task 3: Ships-to country fact

**Files:**
- Modify: `packages/api/src/coolhunter_api/domain/profile.py`
- Modify: `packages/api/src/coolhunter_api/application/ports.py` (`StatedFacts.country`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/gateway_intent.py` (`FactsReading.country`, one prompt line)
- Modify: `packages/api/src/coolhunter_api/application/facts.py` (apply, summary, forget)
- Create: `packages/api/src/coolhunter_api/domain/country.py`
- Test: `packages/api/tests/test_profile.py`, `test_facts.py`, `test_gateway_intent.py`, `test_country.py`

**Interfaces:**
- Produces:
  - `FactKind` gains `"country"`; `FACT_KINDS` and `STALENESS` (None) gain it too.
  - `Profile.country: CountryFact | None`, where `CountryFact(code: str matching ^[A-Z]{2}$, confirmed_at)`.
  - `Profile.country_asked_at: AwareDatetime | None` records the open question.
- Produces: `country_for_currency(currency: str) -> str | None` in `domain/country.py`. It maps single-country currencies (USD→US, GBP→GB, CAD→CA, AUD→AU, NZD→NZ, JPY→JP, CHF→CH, SEK→SE, NOK→NO, DKK→DK, MXN→MX, BRL→BR, INR→IN, SGD→SG, HKD→HK, KRW→KR, PLN→PL, CZK→CZ, ZAR→ZA) and returns None for EUR and anything else.
- Produces: `StatedFacts.country: str | None`. The Router prompt line reads: `- country: the country they want things shipped to or live in, as an ISO 3166-1 alpha-2 code, only if the message names it.`

- [ ] **Step 1: Write failing tests:**
  - `test_country_fact_never_stale`;
  - `test_profile_reads_old_json_without_country` (an old JSONB row still loads);
  - `test_country_for_currency` (`"GBP"→"GB"`, `"EUR"→None`, `"XYZ"→None`);
  - `test_stated_country_is_saved_and_summarised`: the summary contains "ships to GB";
  - `test_forget_country`;
  - `test_reading_maps_country` in `test_gateway_intent.py`: a reading with `country: "es"` gives `"ES"`, and `"Spain"` gives None.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** Facts follow the same path as `match`: setting a fact clears `country_asked_at`.
- [ ] **Step 4: Run** `uv run pytest packages/api/tests -q -k "profile or facts or gateway_intent or country"`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: keep the ships-to country as a profile fact`

### Task 4: Router reads the search fields

**Files:**
- Modify: `packages/api/src/coolhunter_api/application/ports.py` (`SearchAsk`, `Intent.search`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/gateway_intent.py`
- Modify: `packages/api/src/coolhunter_api/entrypoints/conversation_eval.py` (two scripted conversations)
- Test: `packages/api/tests/test_gateway_intent.py`, `test_conversation_eval.py`

**Interfaces:**
- Produces: `SearchAsk(garment_class: str | None, colour: str | None, gender: Literal["Female","Male","Unisex"] | None, more: bool = False)`. `garment_class` is one of `CLASS_NAMES` or None. `colour` is at most 30 chars, with URLs dropped.
- Produces: `Intent.search: SearchAsk = SearchAsk(...)`, all fields None or False by default.
- Prompt lines to add after `query:`:
  - `search: for find and revise only. garment_class: the garment's class; colour: a colour the message names; gender: only if the message says women's, men's or unisex; more: true when they ask for more of the last results.`
  - `For revise, "under 50" is a budget fact as above.`

- [ ] **Step 1: Write failing tests:**
  - `test_reading_maps_search_fields`;
  - `test_search_fields_clipped_and_urls_dropped`;
  - `test_unknown_garment_class_rejected_to_none`.
- [ ] **Step 2: Add scripted conversations** in `conversation_eval.py`:
  - "Find me a white linen shirt" expects `kind=find`, `search.garment_class` set and `query` containing "linen";
  - "show me more" after it expects `kind=revise` and `more=True`;
  - "under 50 dollars" expects `kind=revise` and `facts.budget.max_price == 50`.
- [ ] **Step 3: Run** `uv run pytest packages/api/tests/test_gateway_intent.py packages/api/tests/test_conversation_eval.py -q`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 4: Commit** `feat: read the garment, colour and gender of a search in the Router`

### Task 5: Catalog cache and FindProducts

**Files:**
- Create: `packages/api/src/coolhunter_api/application/catalog_cache.py`
- Create: `packages/api/src/coolhunter_api/application/find_products.py`
- Create: `packages/api/src/coolhunter_api/domain/palette_colours.py`
- Test: `packages/api/tests/test_catalog_cache.py`, `test_find_products.py`

**Interfaces:**
- Consumes: Task 1 (`CatalogSearch`, types), Task 3 (`Profile.country`, `country_for_currency`) and Task 4 (`Intent.search`).
- Produces: `CachedCatalog(inner: CatalogSearch, clock: Clock, ttl_seconds: int = 300, max_entries: int = 2000)`, which implements `CatalogSearch`.
  - `search` passes through and puts each returned product in the cache under its product id.
  - `lookup` serves fresh entries from the cache and asks `inner` once for the rest.
  - Entries older than `ttl_seconds` count as misses. The least recently used entry is dropped past `max_entries`.
  - `Gone` results are not cached.
- Produces: `SHOPIFY_COLOURS: Mapping[str, tuple[str, ...]]`, mapping each palette colour name in `PALETTES` to plain colour words (for example "Warm Coral"→("coral","orange","pink")). A test checks that every palette name is covered.
- Produces: `LastSearch(query: str, filters: CatalogFilters, cursor: str | None)`.
- Produces: `FindProducts(catalog: CatalogSearch)` with `async __call__(self, intent: Intent, text: str, profile: Profile, last: LastSearch | None) -> Found`, where `Found` is one of:
  - `Results(search: LastSearch, items: tuple[ProductRef, ...], shown: tuple[CatalogProduct, ...], fresh_restart: bool)`;
  - `NoResults(search: LastSearch)`;
  - `NeedCountry()`;
  - `Busy()`.

**Rules:**
- **Country:** `profile.country`, else `country_for_currency(profile.budget.currency)`, else `NeedCountry`.
- **Query:**
  - `intent.query`, or the text when that is None;
  - a revise with `more` reuses `last.query` and `last.cursor`;
  - a revise without `more` reuses `last.query` with a new max price;
  - a revise with `last is None` is treated as a find (Review Focus 2).
- **Max price:** `intent.facts.budget.max_price` (with its currency, else the profile's), else `profile.budget.max_price`.
- **Sizes:** the profile `SizeFact` values for `intent.search.garment_class`.
- **Colours:** `intent.search.colour` only. The palette is never used as a filter.
- **Ranking:**
  1. variants whose `options["Size"]` is in the sizes;
  2. then products whose title or variant Color option contains a `SHOPIFY_COLOURS` word of the season's palette;
  3. then Shopify's order.

  The ordering is stable. Keep 6, and each `ProductRef` names the best variant (in size, then available).
- **Errors:** `CatalogBusy` → `Busy`. A cursor search that raises `UpstreamError` is retried once without the cursor, with `fresh_restart=True` (Review Focus 4).

- [ ] **Step 1: Write failing cache tests:**
  - `test_lookup_served_from_cache_after_search`: the inner lookup is not called;
  - `test_entries_expire_after_five_minutes` (with the clock advanced 301 s, the inner lookup is called);
  - `test_lru_drops_oldest_past_max`;
  - `test_gone_not_cached`;
  - `test_cache_never_persists`: `CachedCatalog` has no store argument. This is a structural test via `inspect.signature`.
- [ ] **Step 2: Write failing FindProducts tests** with `FakeCatalog`:
  - `test_need_country_without_country_or_single_country_currency`;
  - `test_country_from_gbp_budget`;
  - `test_message_budget_wins_over_profile` (Review Focus 3: a GBP message with a US profile gives `currency="GBP"` in the filters);
  - `test_size_filter_from_garment_class`;
  - `test_palette_ranks_but_does_not_filter`;
  - `test_in_size_variant_ranked_first`;
  - `test_more_uses_last_cursor`;
  - `test_revise_without_last_is_find`;
  - `test_stale_cursor_restarts`;
  - `test_busy`;
  - `test_keeps_six`;
  - `test_every_palette_colour_mapped`.
- [ ] **Step 3: Run** `uv run pytest packages/api/tests/test_catalog_cache.py packages/api/tests/test_find_products.py -q`. Expected: FAIL, then implement, then PASS, and `uv run lint-imports` is kept.
- [ ] **Step 4: Commit** `feat: find catalog products with the profile's size, budget and colours`

### Task 6: The finder node

**Files:**
- Modify: `packages/api/src/coolhunter_api/entrypoints/shopper_graph.py`
- Modify: `packages/api/src/coolhunter_api/application/phrasings.json` and the phrasebook constants
- Modify: `packages/api/src/coolhunter_api/entrypoints/shopper_api.py` (`ShopperDeps.find_products`, `catalog_enabled`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/container.py` (`find_products` from `CachedCatalog(catalog)`)
- Test: `packages/api/tests/test_shopper_graph.py`, `test_phrasebook.py`, `test_shopper_api.py`

**Interfaces:**
- Consumes: Task 5 `FindProducts`, `LastSearch`, `Found`.
- Produces:
  - `Route` gains `"finder"`;
  - `choose_route(..., catalog: bool = False)` sends `find` and `revise` to `"finder"` when `catalog` is set, and to `"coming_soon"` otherwise;
  - `pick` and `correction` stay `coming_soon`;
  - an image still goes to `coming_soon` unless it is a selfie the study awaits.
- Produces: the part `{"type": "data-products", "data": {"query": str, "filters": {...CatalogFilters as JSON}, "cursor": str|None, "items": [{"product_id": str, "variant_id": str|None}]}}`.
- Produces: `last_search(messages) -> LastSearch | None`, which reads the newest `data-products` part in the conversation's stored messages.
- **Phrasebook lines** (wording left to the builder; the list is fixed):
  - `FOUND`: count, garment words, applied size, max price with currency, country. No price of an item, no shop name.
  - `FOUND_FRESH`: as `FOUND`, plus "the earlier list had moved on, so these are new".
  - `NONE_FOUND`: names the filters and offers to drop one.
  - `ASK_COUNTRY`: "Which country should I search shops that ship to?"
  - `CATALOG_BUSY`: "try again shortly".

  Update `HELP` and `COMING_SOON` to say searching words works, while photos and picks are not live yet.
- **Asking the country:**
  - `NeedCountry` sets `profile.country_asked_at`.
  - The next message's stated `country` fact is saved by the Stylist path. The pending search is not resumed: the reply invites the person to ask again.

- [ ] **Step 1: Write failing tests:**
  - `test_find_routes_to_finder_only_when_enabled`;
  - `test_pick_and_photo_stay_coming_soon`;
  - `test_finder_reply_has_no_price_or_shop`: with a FakeCatalog whose seller is "Shop X" and price 123.45, the reply contains neither "Shop X" nor "123";
  - `test_products_part_holds_only_ids_query_filters_cursor`: the exact key set;
  - `test_show_more_reads_last_products_part`;
  - `test_ask_country_sets_asked_at`;
  - `test_busy_reply`;
  - `test_phrasebook_has_finder_lines`.
- [ ] **Step 2: Run** `uv run pytest packages/api/tests/test_shopper_graph.py packages/api/tests/test_phrasebook.py packages/api/tests/test_shopper_api.py -q`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 3: Run the full suite:** `uv run pytest -q`. Expected: all pass. Today's count is 2995 passed, so expect that plus the new tests.
- [ ] **Step 4: Commit** `feat: answer find and revise with catalog results in the shopper`

### Task 7: Products endpoint

**Files:**
- Modify: `packages/api/src/coolhunter_api/entrypoints/shopper_api.py` (route `GET /v1/products`)
- Test: `packages/api/tests/test_shopper_api.py`

**Interfaces:**
- Consumes: the same `CachedCatalog` instance the finder uses, held on `Wiring` as `catalog`. It must be one instance, so a search warms the lookups.
- Produces: `GET /v1/products?ids=<product_id>[:<variant_id>],...&country=XX`, behind Clerk auth.
  - The response is `{"products": [{"product_id", "variant_id", "gone": bool, "title"?, "image_url"?, "price"? (string decimal), "currency"?, "seller"?, "url"?, "available"?, "size"?}]}`, in request order.
  - `422` for more than 24 ids, an id not matching `PRODUCT_ID`, or a country not matching `^[A-Z]{2}$` (Review Focus 5).
  - `503` `catalog-busy` on `CatalogBusy`.
  - `404` when `catalog_enabled` is off.

- [ ] **Step 1: Write failing tests:**
  - `test_products_requires_auth`;
  - `test_products_rejects_bad_ids_and_too_many`;
  - `test_products_maps_found_and_gone_in_order`;
  - `test_products_busy_is_503`;
  - `test_products_404_when_disabled`;
  - `test_search_then_products_hits_cache`: one FakeCatalog lookup call is expected for zero ids after the search.
- [ ] **Step 2: Run** `uv run pytest packages/api/tests/test_shopper_api.py -q`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 3: Commit** `feat: serve product cards from a short-lived catalog lookup`

### Task 8: Shared Redis catalog cache

The owner's decision (2026-12-13): the shopper runs as several short-lived Vercel containers, so the in-process cache misses whenever a card lookup lands on another container than its search. One Redis serves them all. The in-process `CachedCatalog` stays as the fallback.

**Files:**
- Create: `packages/api/src/coolhunter_api/infrastructure/redis_catalog_cache.py`
- Modify: `packages/api/src/coolhunter_api/platform/settings.py` (`catalog_redis_url`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/container.py` (`cached_catalog` picks Redis or in-process)
- Modify: `compose.shopper.yaml` (a local `redis` service with persistence off), `.env.example` (the env name only), `shopper.just` (if the local `up` needs it)
- Test: `packages/api/tests/test_redis_catalog_cache.py`, `test_settings.py`, `test_container.py`

**Interfaces:**
- Consumes: Task 5's `CachedCatalog` contract and its tests' cases; the `redis_stores.RedisCache` failure pattern (`_FAILURES`, log the exception type only).
- Produces: `RedisCatalogCache(inner: CatalogSearch, client: Redis, ttl_seconds: int = 300, prefix: str = "catalog:")`, implementing `CatalogSearch` with `CachedCatalog`'s semantics:
  - `search` passes through, then writes each product as `SET {prefix}{country}:{product_id} <product JSON> EX ttl_seconds` in one pipeline.
  - `lookup` reads every ref with one `MGET`. A hit for a variant ref must contain that variant; misses go to `inner.lookup` once; results keep ref order; found products are written back with the same expiry; `Gone` is never written.
  - Any Redis failure (`redis.RedisError`, `OSError`, `asyncio.TimeoutError`) counts as a miss or a dropped write, logs only the exception type, and never fails the search or the lookup. A value that no longer parses counts as a miss.
  - No LRU of its own: the instance's `maxmemory-policy` (`allkeys-lru`) and the expiry bound it.
- Produces: setting `catalog_redis_url: SecretStr | None = None` (env `COOLHUNTER_CATALOG_REDIS_URL`; empty means unset). It is separate from the vision API's `redis_url`, which the shopper never reads.
- Produces: the container's `cached_catalog` Singleton (ruling R3) is a `RedisCatalogCache` when `catalog_redis_url` is set, and `CachedCatalog` otherwise. The Redis client uses `_REDIS_TIMEOUT_SECONDS` and is closed with the other clients.

- [ ] **Step 1: Write failing tests** with `fakeredis.aioredis.FakeRedis` and `FakeCatalog`:
  - every case of `test_catalog_cache.py` that is not about LRU, rewritten for `RedisCatalogCache` (served from cache after search, per country, variant hit only when the variant is present, `Gone` not written, ref order kept);
  - `test_every_write_carries_the_expiry`: after a search and a lookup, every `catalog:*` key has a TTL in (0, 300];
  - `test_redis_down_reads_as_miss`: a client whose calls raise `redis.ConnectionError` still returns the inner results for search and lookup;
  - `test_unparseable_value_is_a_miss`;
  - `test_values_hold_no_user_data`: the stored JSON holds only the `CatalogProduct` fields;
  - `test_settings_reads_catalog_redis_url` (empty string → None);
  - `test_container_picks_redis_when_url_set` and `..._in_process_when_unset`.
- [ ] **Step 2: Run** `uv run pytest packages/api/tests/test_redis_catalog_cache.py packages/api/tests/test_settings.py packages/api/tests/test_container.py -q`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 3: Local Redis.** Add a `redis` service to `compose.shopper.yaml` running `redis-server --save "" --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru`. Add `COOLHUNTER_CATALOG_REDIS_URL=` to `.env.example` (name only). Run the full suite: `uv run pytest -q`.
- [ ] **Step 4: Commit** `feat: share the catalog cache across containers through Redis`

**Owner steps (not code, before staging):** pick the hosted Redis. It must offer persistence off (no RDB/AOF snapshots) and a region in AWS us-west-2, next to the API (ADR 0015). Set `COOLHUNTER_CATALOG_REDIS_URL` on Vercel for staging and production. The privacy notice names the provider as a processor of catalog data when search ships.

### Task 9: Product cards in the web app

**Files:**
- Create: `apps/web/app/api/products/route.ts`
- Modify: `apps/web/components/data-parts.tsx` (`ProductsPart`, registered as `products`)
- Test: `apps/web/tests/products.test.ts`, `apps/web/tests/routes.test.ts`

**Interfaces:**
- Consumes: Task 7's endpoint. The route forwards `GET` with its query string through `toShopper(request, "/v1/products" + search)` from `@/lib/api-route`, as the conversation routes do.
- **`ProductsPart`:**
  - It reads `data.items` and `data.filters.country`, then fetches `/api/products?ids=…&country=…` once per mount.
  - It renders a list of cards: image (`alt` = title), title, `price currency`, seller, the size option when present, and an `<a href={url} target="_blank" rel="noopener noreferrer">Open in shop</a>` that leaves `url` untouched.
  - A gone item shows "No longer available" and no link. On a fetch error it shows "Couldn't load these items. Try again shortly."
  - It renders nothing for malformed data.

- [ ] **Step 1: Write failing tests:**
  - `routes.test.ts`: `/api/products` forwards to `/v1/products` with the query string intact;
  - `products.test.ts`: the card link equals the given URL, including its `_gsid` parameter; gone items have no link; malformed data renders null.
- [ ] **Step 2: Run** `pnpm -C apps/web test` and `pnpm -C apps/web typecheck`. Expected: FAIL, then implement, then PASS.
- [ ] **Step 3: Commit** `feat: show catalog product cards in the chat`

### Task 10: ADR, docs and deletion coverage

**Files:**
- Create: `docs/adr/0017-search-the-shopify-global-catalog-keep-ids-refetch-for-display.md`
- Modify: `docs/adr/README.md`, `docs/adr/0002-…md` (a "Superseded in part by 0017" line), `docs/product.md`, `docs/agent.md`, `docs/app.md`, `GLOSSARY.md`
- Test: `packages/api/tests/test_purge.py`, `packages/api/tests/test_forget_me.py`

- [ ] **Step 1: Write the deletion tests.**
  - `test_purge_removes_conversation_with_products_part`;
  - `test_forget_me_removes_products_parts`.

  Each stores a message with a `data-products` part and asserts it is gone after the purge or forget.
- [ ] **Step 2: Run** them. Expected: PASS, because the existing paths delete messages whole. If either fails, fix the deletion path in this task.
- [ ] **Step 3: Write ADR 0017** with the spec's content: the decision, the recipient (search words, filters and country; never the user key, name or email), the catalog-data table, the reply-never-states-prices rule, the MCP SDK finding and the spike result. Add it to the index, and add the supersede line to 0002.
- [ ] **Step 4: Update the docs.**
  - `product.md`: searching moves to "today" (words only, behind the rollout), and the photo stays "coming".
  - `agent.md`: the finder node in the architecture diagram, plus run-policy lines (one catalog call per turn, 8 s, no retry) and the data rule.
  - `app.md`: `/v1/products`, `/api/products`, the agent profile path, the env names (including `COOLHUNTER_CATALOG_REDIS_URL`) and the local Redis service.
  - `GLOSSARY.md`: "catalog product".
- [ ] **Step 5: Check** with `python3 /private/tmp/claude-501/s/264397671690/scratchpad/doccheck.py links README.md docs/*.md docs/adr/README.md` (recreate the link check if the scratchpad was cleared). Expected: ok.
- [ ] **Step 6: Commit** `docs: record the Shopify catalog decision and document search`

### Task 11: End-to-end check (owner-visible, no code)

- [ ] Locally, with `COOLHUNTER_CATALOG_ENABLED=true`:
  - "find me a white linen shirt under 80 dollars" shows 6 cards;
  - "show me more" shows the next 6;
  - "under 50" narrows the results;
  - in a fresh account, "find me jeans" asks for the country.
- [ ] Reopen the chat after 6 min. The network tab shows a fresh `/api/products` lookup, and the prices render.
- [ ] Logfire: the `catalog search_catalog` span carries only `tool`, `count` and `status`.
- [ ] Redis: after a search, `redis-cli --scan --pattern 'catalog:*'` lists keys whose `TTL` is at most 300, and `CONFIG GET save` / `CONFIG GET appendonly` show persistence off.
- [ ] Close bead `coolhunter-vision-yma` with the decision (`bd close coolhunter-vision-yma --reason "…"`).
