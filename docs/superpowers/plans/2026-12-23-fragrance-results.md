# Fragrance results in the workspace Implementation Plan (PR 3 of the perfume work)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** What `find_fragrances` finds shows as cards in the results panel, and a compare of two or three fragrances shows as a side-by-side view, with our own reasons, a 10ML credit, and the privacy notice and docs brought up to date.

**Architecture:** A new chat part `data-fragrances` (kind `results` or `compare`) built by the API from the advisor's answer, holding provider ids, name, house, concentration and our own reason strings; notes and the "try" link are fetched when the panel opens through a new authenticated `GET /v1/fragrances` and a web proxy, and the cards degrade to name and house when that fails. The web reuses the results panel shell (desktop pane, mobile sheet, focus handling, open and close) with a second kind of reference; the product grid and paging are not reused.

**Tech Stack:** Python 3.14 FastAPI, LangGraph shopper, Next.js 16, vitest, biome.

**Spec:** `docs/superpowers/specs/2026-12-20-personalized-search-design.md` (Milestone 2), ADR 0017 (what chats store), ADR 0019 (10ML; the addendum from PR 2), and the PR 3 outline the user approved: store name and house in the part; results auto-open on desktop. Stacked on PR #91 (`feat/fragrance-tools`).

## Global Constraints

- The part stores ids, name, house, concentration, our reason strings, an item status, our conflict strings, the taste terms used, three flags and a title. It never stores notes, links, `character`, `differences`, `closeness` or any provider free text, and never the person's own words (the title is built from enums, never from what they typed).
- The detail endpoint returns notes (at most 5, `key_notes` else the pyramid, deduplicated), `projection_label`, `year`, `audience` and one https link on host `10ml.com` (the adapter's `source_url`, re-checked on the web). It never returns `character`, `differences` or `closeness`. Provider text is clipped as the model lines are.
- Credit: every fragrance view shows `FragranceCredit` (`DATA_CREDIT`, `DATA_CREDIT_URL` from `lib/fragrance-quiz.ts`). External links open in a new tab with `rel="noopener noreferrer"`.
- The compare view builds its text from note sets on the web (shared notes, notes only one has, accords); it never shows the provider's sentences. At most 3 columns. A lookup that is not found is "Not in 10ML's index", another version is "Another version"; never a lookalike.
- No paging: a results part holds at most 6 items (the advisor's `_SHOWN`). The reference carries no cursor.
- Results parts open by themselves on desktop after a run, as clothing searches do. A compare part never opens by itself.
- The panel stays one panel: `RESULTS_PANEL_ID`, Escape, heading focus and the mobile focus trap behave as for clothing. Reduced motion: any new animation honours `prefers-reduced-motion` exactly as the existing cards do.
- A part of any shape the web does not read (older, newer, malformed) renders nothing and never throws. Parsers read leniently and skip an unreadable item.
- With `fragrance_tools_enabled` off the API makes no fragrance part and `GET /v1/fragrances` answers 404; the web does not depend on the flag. Do not flip the flag in this PR.
- The part is versioned (`v: 1`). Unknown `v` is ignored by the web.
- Forget-me, conversation delete and the 30-day purge cover the part with no code change because it lives in message `parts`; tests pin that.
- Commit messages plain and conventional, no attribution trailer. Never `git stash`. Never read `.env`. No live evals, no network, no Docker in subagents.

## Review Focus

- A part from a previous deploy or a malformed item (missing id, reasons not a list, unknown kind) renders nothing and breaks nothing.
- The detail lookup fails or times out for some ids: the cards still show name and house, and the panel stays usable.
- A search with no reasons for an item shows "Also in the index", never a match claim.
- The compare of two fragrances where one note list is missing: no shared-notes line is invented.
- Keyboard and screen-reader use: the reference button announces the count; the compare table has real column and row headers; the mobile compare stacks and never scrolls sideways.
- A conversation opened from history shows the button but does not auto-open; the detail fetch happens only when the panel opens.

## File Structure

- Create `application/fragrance_part.py`: `fragrances_part(...)` builders from `FragranceAnswer` and the inspected items.
- Modify `infrastructure/shopper_agent.py`: `TurnContext.fragrance_parts`, the `find_fragrances` and `inspect_fragrances` closures, `ShopperReply`.
- Modify `application/ports.py` (`ShopperReply`) and `entrypoints/shopper_graph.py`: carry and emit the part, docstring.
- Create `application/fragrance_details.py` and modify `entrypoints/shopper_api.py`, `infrastructure/container.py`: `GET /v1/fragrances`.
- Create `apps/web/app/api/fragrances/route.ts`, `apps/web/lib/fragrances.ts` (parsers, reference, details client), `apps/web/lib/fragrance-compare.ts`, `apps/web/components/fragrance-results.tsx`, `apps/web/components/fragrance-compare.tsx`.
- Modify `apps/web/components/data-parts.tsx`, `search-results-panel.tsx`, `lib/search-results-controller.ts`.
- Modify `apps/web/app/privacy/page.tsx`, ADR 0019 addendum, `docs/agent.md`, `docs/app.md`, `GLOSSARY.md`, `README.md`.
- Tests beside each.

## Task 1: The part, built by the API

**Files:** create `application/fragrance_part.py`; modify `infrastructure/shopper_agent.py`, `application/ports.py`, `entrypoints/shopper_graph.py`; tests `tests/test_fragrance_part.py`, `tests/test_shopper_fragrance.py`, `tests/test_shopper_graph.py`, `tests/test_forget_me.py`, `tests/test_purge.py`.

**Interfaces:** Produces, in `application/fragrance_part.py`:
- `FRAGRANCE_PART_VERSION = 1`
- `def results_part(answer: FragranceAnswer, request: FragranceRequest, *, search_id: str) -> dict[str, JsonValue] | None` — None unless `answer.status == "results"` and items exist. Data shape:
  `{"v": 1, "kind": "results", "search_id": str, "title": str, "items": [{"id", "house", "name", "concentration": str|None, "reasons": [str], "status": "found"}], "taste_used": [str], "generic": bool, "relaxed": bool, "nothing_matched": bool}`.
  `title` is `"Fragrance picks"` plus `" for "` and the request's occasion, season and audience words (enums, joined by `", "`) when set, at most 120 characters; for `similar` and `alternatives` it is `"Fragrances like the one you named"`; it never contains the request's description, notes or names.
- `def compare_part(items: Sequence[InspectedFragrance], *, search_id: str) -> dict[str, JsonValue] | None` — None unless at least 2 items have `in_comparison` and a profile; at most 3 kept (the first three compared). Data: `{"v": 1, "kind": "compare", "search_id", "title": "Comparing N fragrances", "items": [{"id", "house", "name", "concentration", "reasons": [], "status": "found"|"assumed_concentration", "conflicts": [str]}]}`; `conflicts` are our own strings from `InspectedFragrance.conflicts`.
- `ShopperReply.fragrances: tuple[dict[str, JsonValue], ...] = ()` in `application/ports.py`; `TurnContext.fragrance_parts: list[dict[str, JsonValue]]`.
- The graph's `agent` node appends `_part("fragrances", **data)` after the products parts for each, with a fresh `uuid4().hex` as `search_id`.

- [ ] **Step 1: Write the failing tests.** In `test_fragrance_part.py`: `test_results_part_holds_ids_names_reasons_and_nothing_provider_written` (build an answer whose profile has `character`, `source_url`, `key_notes`, `pyramid`; assert none of those values appear anywhere in the JSON-dumped part); `test_title_is_built_from_enums_only` (a request description "something for my ex" never appears; occasion and season do); `test_no_part_without_results` (status `not_in_index`, `needs_question`, `fragrance_free`, `unavailable` and an empty item list each give None); `test_compare_part_keeps_compared_items_only` (a `not_in_index` and an `other_version` item are dropped; fewer than 2 left gives None; at most 3 kept); `test_compare_part_carries_conflicts_and_assumed_status`.
- [ ] **Step 2: Run them** (`cd packages/api && uv run --locked pytest tests/test_fragrance_part.py -q`): fail, module missing.
- [ ] **Step 3: Implement `fragrance_part.py`** per the interface.
- [ ] **Step 4: Wire the turn.** In the `find_fragrances` closure, when `advised` returns an answer, append `results_part(answer, request, search_id="")` to `ctx.fragrance_parts` if it is not None; in `inspect_fragrances` with `compare=True`, `inspected` must also hand back the `FragranceInspection` items (change its return to `(payload, items)`), then append `compare_part(items, search_id="")`. `ShopperAgent.turn` returns them in `ShopperReply.fragrances`. In `shopper_graph.py` set the real `search_id` when emitting. Tests in `test_shopper_fragrance.py`: a find with results leaves one part on the context; a find with `needs_question` leaves none; a compare of two leaves a compare part; with the flag off no tool is bound so no part is possible. Tests in `test_shopper_graph.py`: a turn whose reply carries one results part emits a `data-fragrances` part after any products part, with a 32-hex `search_id`, and a turn with none emits none.
- [ ] **Step 5: Pin the storage rule.** In `test_shopper_graph.py`, `test_a_stored_fragrance_part_holds_only_the_planned_keys`: the part's data keys are exactly the planned set, and each item's keys exactly `id, house, name, concentration, reasons, status` (plus `conflicts` for compare). In `test_forget_me.py` and `test_purge.py` add a message holding a `data-fragrances` part to the existing fixtures and assert it is gone after forget-me and after a purge of an idle conversation.
- [ ] **Step 6: Run** the five test files, then the full API suite, `uv run --locked ruff check` on touched files and `uv run lint-imports --config packages/api/pyproject.toml`: green.
- [ ] **Step 7: Commit** `feat: emit a fragrances part when the shopper finds or compares fragrances`.

## Task 2: Details for the panel

**Files:** create `application/fragrance_details.py`; modify `entrypoints/shopper_api.py`, `infrastructure/container.py`; create `apps/web/app/api/fragrances/route.ts`; tests `tests/test_fragrance_details.py`, `tests/test_shopper_api.py`, `apps/web/tests/fragrances-route.test.ts` (match the existing products route test's style).

**Interfaces:** Produces:
- `application/fragrance_details.py`: `class FragranceDetails(BaseModel)` with `id: str`, `notes: tuple[str, ...]`, `accords: tuple[str, ...]`, `projection_label: str | None`, `year: int | None`, `audience: str | None`, `url: str | None`; `class FragranceDetailService` with `__init__(self, discovery: FragranceDiscoveryPort)` and `async def details(self, ids: Sequence[str]) -> tuple[FragranceDetails, ...]` — at most 6 ids, each looked up with the port's `get` (the adapter's 5-minute cache applies), up to 3 at a time, a failed or unknown id left out, order kept, notes at most 5 (`key_notes` else the pyramid, deduplicated), text clipped, `url` only when https and host `10ml.com`.
- `GET /v1/fragrances?ids=a,b,c` (authenticated like `/v1/products`; ids are provider ids matching `^[A-Za-z0-9_-]{1,64}$`, at most 6, else `InvalidChatRequest`; 404 when the container has no discovery because `fragrance_tools_enabled` is off) returning `{"fragrances": [FragranceDetails as JSON]}`.
- Web proxy `GET /api/fragrances?ids=` forwarding only `ids`, as `app/api/products/route.ts` does.

- [ ] **Step 1: Failing tests.** `test_details_returns_notes_url_and_nothing_provider_written` (a profile with `character` and `differences`-like text: not in the output); `test_a_failed_id_is_left_out_and_the_rest_returned`; `test_more_than_six_ids_refused`; `test_a_non_10ml_url_is_dropped`; in `test_shopper_api.py`: 401 without a session as `/v1/products` behaves, 404 flag-off, 200 with a stub discovery, bad id 400/422 as the products route does for bad refs; the route test: only `ids` is forwarded.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** the service, the route, the container wiring (the service exists only when the 10ML discovery is built), and the proxy.
- [ ] **Step 4: Run** the focused tests, full API suite, ruff, lint-imports, `pnpm --filter web lint` and the web route test: green.
- [ ] **Step 5: Commit** `feat: serve notes and links for fragrances the panel shows`.

## Task 3: The reference, the button and auto-open

**Files:** create `apps/web/lib/fragrances.ts`; modify `apps/web/lib/search-results-controller.ts`, `apps/web/components/data-parts.tsx`; tests `apps/web/tests/fragrances.test.ts`, `search-results-controller.test.ts`, `search-results-panel.test.ts`.

**Interfaces:** Produces, in `lib/fragrances.ts`:
- `type FragranceItem = { id: string; house: string; name: string; concentration: string | null; reasons: string[]; status: "found" | "assumed_concentration"; conflicts: string[] }`
- `type FragrancesPartData = { kind: "results" | "compare"; searchId: string; title: string; items: FragranceItem[]; tasteUsed: string[]; generic: boolean; relaxed: boolean; nothingMatched: boolean }`
- `function parseFragrancesPart(data: unknown): FragrancesPartData | null` — null for unknown `v`, unknown kind, missing `search_id`, or no readable item; skips an unreadable item; caps at 6 (results) or 3 (compare); trims strings.
- `type FragranceDetail = { id: string; notes: string[]; accords: string[]; projectionLabel: string | null; year: number | null; audience: string | null; url: string | null }` and `async function fetchFragranceDetails(ids: string[], signal: AbortSignal): Promise<FragranceDetail[] | null>` (null on any failure; `url` re-checked https and host `10ml.com`).
- In the controller: `SearchReference` gains `fragrances: FragrancesPartData | null` (null for clothing; clothing references keep today's fields and tests). `toReference` for a fragrance part sets `items: []`, `matches: []`, `cursor: null`, `country: ""`, `filters` empty, `fragrances: part`. `afterRun` also reads `name === "fragrances"` parts. The controller never calls product `lookup` or `nextBatch` for a reference with `fragrances` set. `afterRun` marks which references may auto-open: results references are returned in `searches`, compare references are not (they are returned in a new `compares` array and `useNewSearches` selects them with the reason `"history"`-like no-open mode the controller already has for non-new selections; if none exists, add one).
- `FragrancesReferenceButton({ part, current, onOpen })` and `FragrancesPart` in `data-parts.tsx`, registered as `DATA_PARTS.by_name.fragrances`. Button text: "View results" with "N fragrances" for results; "Compare N fragrances" for compare; "No matches" is never shown (no part is built without items). Same classes, `aria-controls` and `aria-current` as `SearchReferenceButton`.

- [ ] **Step 1: Failing tests.** `fragrances.test.ts`: parser accepts a good results part and a good compare part; returns null for `v: 2`, kind `"other"`, missing `search_id`, `items: "x"`, and a part whose items are all unreadable; skips one bad item among good ones; caps; `fetchFragranceDetails` returns null on a non-200 and on a thrown error and drops a non-10ml url. Controller tests: a fragrance reference selects, opens and closes like a clothing one; selecting it never calls `lookup`; `afterRun` returns a results part in `searches` and a compare part only in `compares`; a clothing-only run is unchanged. Panel test: `DATA_PARTS.by_name` has `fragrances`; the button says "Compare 2 fragrances" and "6 fragrances" correctly, singular for one.
- [ ] **Step 2: Run, see them fail** (`pnpm --filter web test -- fragrances`).
- [ ] **Step 3: Implement.** One line on approach: extend `SearchReference` with the nullable field rather than a union so every existing call site keeps compiling; branch only where product-only behaviour lives.
- [ ] **Step 4: Run** the web tests and `pnpm --filter web lint`: green.
- [ ] **Step 5: Commit** `feat: open fragrance results from the chat like clothing results`.

## Task 4: The fragrance cards

**Files:** create `apps/web/components/fragrance-results.tsx`; modify `apps/web/components/search-results-panel.tsx`; tests `apps/web/tests/fragrance-results.test.ts` (render tests in the repo's existing style, e.g. `renderToStaticMarkup`).

**Interfaces:** Consumes Task 3's types. Produces `FragranceResultsView({ part, details }: { part: FragrancesPartData; details: FragranceDetail[] | null | "loading" })` and a hook `useFragranceDetails(part)` that fetches once when the panel shows the reference (abort on close or change) and returns `"loading" | FragranceDetail[] | null`. `ResultsView` renders `FragranceResultsView` (results kind) or Task 5's compare view (compare kind) when `snapshot.selected.fragrances` is set; the header, Close, criteria chips (the `tasteUsed` terms), `aria-live` region and shell are the existing ones. No Previous/Next nav for fragrance references.

- [ ] **Step 1: Failing tests.** A card shows `house · concentration`, the name, the reasons with `aria-label="Why it fits"`, and with details the notes joined by " · ", the projection word and an "Explore on 10ML" link with `target="_blank"` and `rel="noopener noreferrer"`; with details `null` (fetch failed) the card still shows house, name and reasons, and no link; with `"loading"` a skeleton that carries `motion-reduce:animate-none`; an item with no reasons shows "Also in the index" and no "Why it fits" list; `nothingMatched` shows one line saying none of the picks match what they said; `generic` shows "Not tailored yet, tell me what you like"; `relaxed` shows one line saying the search was widened; the credit `FragranceCredit` appears once under the list; a status `assumed_concentration` item shows "Concentration assumed".
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** the component and the hook; reuse the panel's card classes and the quiz result card's note logic (move the shared note-merging function into `lib/fragrances.ts` rather than copying it, and have the quiz card import it, keeping its tests green).
- [ ] **Step 4: Run** the web tests and lint: green.
- [ ] **Step 5: Commit** `feat: show fragrance picks as cards in the results panel`.

## Task 5: The compare view

**Files:** create `apps/web/lib/fragrance-compare.ts`, `apps/web/components/fragrance-compare.tsx`; modify `search-results-panel.tsx`; tests `apps/web/tests/fragrance-compare.test.ts`.

**Interfaces:** Produces `function compareNotes(sets: { id: string; notes: string[]; accords: string[] }[]): { shared: string[]; only: Record<string, string[]>; sharedAccords: string[]; comparable: boolean }` — case-insensitive on trimmed notes, original casing of the first occurrence kept, `comparable` false when fewer than 2 sets have any notes (then no shared or only line is produced). `FragranceCompareView({ part, details })` using a real `<table>` with `<th scope="col">` per fragrance and `<th scope="row">` per row (Notes only this has, Shared notes, Accords, Projection, Year), stacked as a definition list below the `md` breakpoint with no horizontal scroll, our `conflicts` per fragrance as a line under its name, and the credit.

- [ ] **Step 1: Failing tests.** `compareNotes`: shared and only sets for two and three sets; case-insensitive; a set with no notes makes `comparable` false when it leaves fewer than 2; accords shared. View: headers have `scope`; an assumed-concentration item is flagged; details `null` shows names and houses and "Details are not available right now" without a table of notes; the credit shows.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** both.
- [ ] **Step 4: Run** web tests and lint: green.
- [ ] **Step 5: Commit** `feat: compare fragrances side by side in the results panel`.

## Task 6: Privacy, docs and the whole picture

**Files:** modify `apps/web/app/privacy/page.tsx`, `apps/web/tests/privacy.test.ts`, `docs/adr/0019-*.md` (addendum), `docs/adr/0017-*.md` (a one-line pointer in its table), `docs/agent.md`, `docs/app.md`, `GLOSSARY.md`, `README.md`.

- [ ] **Step 1: Failing test.** In `privacy.test.ts`: the page says that chats keep fragrance references (the name, house and reasons of the fragrances shown, not their notes), and that fragrance details shown come from 10ML with credit; and still does not claim anything about notes being stored.
- [ ] **Step 2: Run, see it fail.**
- [ ] **Step 3: Update the page** (the stored-data line for chats and the processor line) and the docs: ADR 0019 addendum (the `data-fragrances` part, why name and house are stored and notes are not, the render-time lookup and its 5-minute cache, no paging, credit), ADR 0017 table row, `docs/agent.md` (the part and the compare), `docs/app.md` (the endpoint and proxy), `GLOSSARY.md` (fragrance reference), README section on what the shopper shows.
- [ ] **Step 4: Run** `pnpm --filter web test`, `pnpm --filter web lint`, the full API suite: green.
- [ ] **Step 5: Commit** `docs: describe the fragrance results part, its stored fields and the 10ML credit`.
