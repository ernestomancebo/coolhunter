# 10ML MCP port Implementation Plan (PR 1 of the perfume work)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a provider-independent fragrance discovery port and a thin 10ML MCP adapter for it, with no change the shopper can see.

**Architecture:** A new `FragranceDiscovery` port in `application/ports.py` with six operations. A new stateless JSON-RPC adapter in `infrastructure/tenml_mcp.py`, in the style of `shopify_catalog.py`. The REST adapter `tenml_catalog.py`, the quiz and its ranking are not touched. Nothing calls the port yet; PR 2 adds the model tools.

**Tech Stack:** Python 3.14, httpx, Tenacity, pydantic, structlog/logfire, pytest with `httpx.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-12-20-personalized-search-design.md` (Milestone 2), ADR 0019, and the findings in `docs/superpowers/plans/2026-12-21-fragrance-mcp-probe.md`, which are binding for the adapter's behaviour.

## Global Constraints

- Endpoint `https://mcp.10ml.com/mcp`, no key. Each call is one stateless POST of a JSON-RPC `tools/call` with headers `Content-Type: application/json` and `Accept: application/json, text/event-stream`. No `initialize`, no session id.
- Only six tools: `recommend_perfumes`, `search_perfumes`, `find_similar_perfumes`, `find_perfume_alternatives`, `get_perfume`, `compare_perfumes`.
- Inputs are search terms, note tags, enums and provider ids only. The port has no parameter for a user key, a profile, or an account identifier.
- `limit` is at most 15: clamp it. A larger value makes the provider answer `isError`.
- Errors arrive as HTTP 200 with `result.isError` true and a plain sentence. Read `isError`, not the HTTP status. The sentence "That is not covered by the 10ML Fragrance Index" means not in the index, which is not an outage.
- A lookup with `found: false` carries unrelated `suggestions`. They are never returned as the item asked for.
- A bare name resolves to one concentration with `exact: true` (bare "Sauvage" gave the EDP). The guard compares the returned id and concentration with the identity asked for. Follow-up calls use provider ids.
- Reliability, as the REST adapter: per-attempt timeout 2.0 s, operation deadline 8.0 s, Tenacity retries on transient statuses (408, 429, 500, 502, 503, 504, 520 to 524) with jitter, `Retry-After` respected, a cooldown after 429, a five-minute in-memory cache of at most 2000 entries, at most 3 calls in flight.
- Telemetry spans carry the tool name, a count and a status only: never a query, a note, a name or a URL.
- Projection and longevity are parsed (integers 1 to 5) and kept as optional data. Nothing in this PR scores with them.
- The fragrance quiz keeps `TenMLCatalog` (REST). Do not change it.
- Commit messages plain and conventional, no attribution trailer. Never use `git stash`. Never read `.env`.

## Review Focus

- A bare name must not pass as a specific concentration (the identity guard), including when the provider answers `exact: true`.
- `isError` with the not-covered sentence maps to `FragranceNotInIndex`, and any other `isError` maps to `FragranceCatalogUnavailable`.
- An unknown-name lookup never leaks its suggestions as the result.
- A reply with missing optional fields (no projection, no pyramid, no links) parses; unknown stays unknown.
- No identifier, profile field or query text reaches a span or a log line.

## File Structure

- Modify `packages/api/src/coolhunter_api/domain/fragrance.py`: optional fields on `FragranceProfile`; add `FragranceRef`, `FragrancePage`, `FragranceLookup`, `Alternative`, `FragranceComparison`, and `matches_identity`.
- Modify `packages/api/src/coolhunter_api/platform/errors.py`: add `FragranceNotInIndex`.
- Modify `packages/api/src/coolhunter_api/application/ports.py`: add `FragranceDiscovery`.
- Create `packages/api/src/coolhunter_api/infrastructure/tenml_mcp.py`: the adapter.
- Modify `packages/api/src/coolhunter_api/platform/settings.py`, `infrastructure/container.py`: URL setting and wiring.
- Modify `packages/api/src/coolhunter_api/entrypoints/cli.py` and `shopper.just`: `smoke-fragrance`.
- Create `packages/api/tests/test_tenml_mcp.py`, `packages/api/tests/test_fragrance_identity.py`, and recorded replies under `packages/api/tests/fixtures/tenml_mcp/`.
- Modify `docs/adr/0019-fragrance-quiz-uses-tenml-and-deterministic-ranking.md`: a short addendum.

## Task 1: Domain types, errors and the port

**Files:** `domain/fragrance.py`, `platform/errors.py`, `application/ports.py`, `tests/test_fragrance_identity.py`.

**Interfaces:**
- Produces, in `domain/fragrance.py` (all frozen, `extra="forbid"`):
  - `FragranceProfile` gains optional `year: int | None`, `audience: Literal["men", "women", "unisex"] | None`, `seasons: tuple[str, ...] | None`, `styles: tuple[str, ...] | None`, `other_versions: tuple[str, ...] | None`. Existing fields and defaults are unchanged.
  - `FragranceRef(name: str, house: str | None = None, concentration: str | None = None, provider_id: str | None = None)`.
  - `FragrancePage(items: tuple[FragranceProfile, ...], next_cursor: str | None, total: int | None)`.
  - `FragranceLookup(status: Literal["found", "assumed_concentration", "not_found"], profile: FragranceProfile | None)`. "assumed_concentration" means the person named no concentration and the provider picked one.
  - `Alternative(profile_id: str, name: str, house: str, closeness: str, why: str)`.
  - `FragranceComparison(perfumes: tuple[FragranceProfile, ...], shared_notes: tuple[str, ...], unique_notes: Mapping[str, tuple[str, ...]], shared_accords: tuple[str, ...], differences: tuple[str, ...], closeness: str | None)`.
  - `matches_identity(profile: FragranceProfile, ref: FragranceRef) -> bool`: true when `provider_id` equals the id, or, without an id, when house (casefolded) and name match and, if `ref.concentration` is set, it equals the profile's concentration (casefolded, "EDP" equals "Eau de parfum" through the existing concentration names). A ref without a concentration never matches a profile whose name carries a different concentration word.
- Produces, in `platform/errors.py`: `FragranceNotInIndex(Exception-style AppError like FragranceCatalogUnavailable)`.
- Produces, in `application/ports.py`, `FragranceDiscovery(Protocol)` with async methods:
  - `recommend(*, likes=(), dislikes=(), liked_notes=(), avoided_notes=(), gender=None, season=None, occasion=None, style=None, family=None, limit=6, cursor=None) -> FragrancePage`
  - `search(*, query=None, house=None, notes_include=(), notes_exclude=(), accords=(), family=None, gender=None, season=None, occasion=None, style=None, limit=6, cursor=None) -> FragrancePage`
  - `similar(provider_id: str, *, steer=None, gender=None, other_houses_only=False, limit=6, cursor=None) -> FragrancePage`
  - `alternatives(provider_id: str, *, closeness=None, limit=5) -> tuple[Alternative, ...]`
  - `get(ref: FragranceRef) -> FragranceLookup`
  - `compare(provider_ids: Sequence[str]) -> FragranceComparison` (2 to 4 ids)
  - All raise `FragranceNotInIndex` or `FragranceCatalogUnavailable`.

- [ ] **Step 1: Write failing tests** in `tests/test_fragrance_identity.py` for `matches_identity`: id equality; house and name with the same concentration; `"Sauvage"` without a concentration against a profile `dior-sauvage-edp` (name "Sauvage Eau de Parfum", concentration "EDP") returns False when the ref names `concentration="EDT"`, and True for the ref with no concentration only when the profile's name has no concentration word the ref lacks (state the rule you implement in a docstring); casing and accents; a flanker ("Sauvage Elixir") never matches "Sauvage".
- [ ] **Step 2: Run, expect FAIL.** `uv run --locked pytest packages/api/tests/test_fragrance_identity.py -q`.
- [ ] **Step 3: Implement** the types, the guard, the error and the port as above. Add a test that `FragranceProfile` still validates every existing quiz fixture unchanged.
- [ ] **Step 4: Run the new tests and `packages/api/tests/test_fragrance*.py`; expect PASS.** Ruff on touched files; `uv run lint-imports --config packages/api/pyproject.toml`.
- [ ] **Step 5: Commit** `feat: add the fragrance discovery port and identity guard`.

## Task 2: The MCP adapter

**Files:** `infrastructure/tenml_mcp.py`, `tests/test_tenml_mcp.py`, `tests/fixtures/tenml_mcp/*.json`.

**Interfaces:**
- Consumes: Task 1's types and port.
- Produces: `class TenMLDiscovery` implementing `FragranceDiscovery`, constructed as `TenMLDiscovery(client: httpx.AsyncClient, url: str = DEFAULT_URL, *, clock=..., sleep=...)`, with `DEFAULT_URL = "https://mcp.10ml.com/mcp"`. Clock and sleep are injectable so tests need no real waiting.

- [ ] **Step 1: Fixtures.** Trim the recorded replies from the probe run (`/private/tmp/claude-501/s/813253455090/scratchpad/probe/mcp_out.json`, the `structured` entries) into small JSON files, one per tool and case: recommend with notes, recommend cold and empty, search, get found, get unknown (with suggestions), compare, similar, alternatives, a not-covered error, a validation error, a page with a `next_cursor`. Strip links' query strings; keep ids and names.
- [ ] **Step 2: Failing tests** with `httpx.MockTransport` for: each tool's request body (tool name, argument names, `limit` clamped to 15, empty arguments omitted, ids used for follow-ups); each reply parsed into the Task 1 types, including a reply with no projection, pyramid or links; `isError` with the not-covered sentence raises `FragranceNotInIndex`; any other `isError` and 5xx after retries raise `FragranceCatalogUnavailable`; `get` of a bare name that the provider resolves to the EDP returns `assumed_concentration`, while a ref asking for the EDT and answered with the EDP returns `not_found`; `found: false` returns `not_found` with `profile=None` and never the suggestions; a 429 with `Retry-After` pauses and later succeeds, and a repeated 429 starts the cooldown so the next call fails fast without a request; a second identical call within five minutes hits the cache (one request); at most 3 in flight; the response may be `text/event-stream` with one `data:` line and must parse.
- [ ] **Step 3: Run, expect FAIL.**
- [ ] **Step 4: Implement** `TenMLDiscovery`: a private `_call(tool, arguments) -> dict` that posts, retries with Tenacity (stop at the 8 s deadline, wait with exponential jitter, honour `Retry-After`), reads `result.structuredContent` (falling back to parsing the text content as JSON when absent), and raises per the rules in Global Constraints. Cache by `(tool, canonical JSON of arguments)`. Parsing functions map a provider perfume dict to `FragranceProfile` (`concentration` as the provider gives it, `projection` and `longevity` only when ints from 1 to 5, `source_url` from the `try` link without its query string). Open one logfire span per call with `tool`, `count`, `status` only.
- [ ] **Step 5: Run the adapter tests; expect PASS.** Ruff, lint-imports.
- [ ] **Step 6: Commit** `feat: add the 10ML MCP discovery adapter`.

## Task 3: Settings, wiring, smoke command and docs

**Files:** `platform/settings.py`, `infrastructure/container.py`, `entrypoints/cli.py`, `shopper.just`, ADR 0019, tests for the setting and the command.

**Interfaces:** Consumes `TenMLDiscovery`. Produces `Settings.tenml_mcp_url: AnyHttpUrl` (default `https://mcp.10ml.com/mcp`), a `fragrance_discovery` member on the container built beside `_fragrance_catalog`, and `python -m coolhunter_api.entrypoints.cli smoke-fragrance`.

- [ ] **Step 1: Failing tests:** the setting default and override; the container builds a `TenMLDiscovery` with the shared timeout and closes its client; `smoke-fragrance` prints only counts and statuses (tools called, number of items, a not-in-index case) and never a name, note or URL.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** The smoke command makes at most 4 calls, paced 1.2 s apart: recommend with one liked note, search, get by id, and an unknown name. Add the `just shopper smoke-fragrance` recipe.
- [ ] **Step 4: ADR 0019 addendum** (one short paragraph): the shopper's fragrance discovery uses the 10ML MCP through `FragranceDiscovery`; the quiz keeps the REST adapter for its favourite-perfume search; the identity, error and coverage rules from the probe.
- [ ] **Step 5: Run the full API suite on a throwaway Postgres, ruff on touched files, `lint-imports`; expect PASS.** Run `just shopper smoke-fragrance` once live through the normal environment; expect counts only.
- [ ] **Step 6: Commit** `feat: wire the fragrance discovery port and add smoke-fragrance`.
