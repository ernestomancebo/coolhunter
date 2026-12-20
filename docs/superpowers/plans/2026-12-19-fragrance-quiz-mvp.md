# Fragrance Quiz MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a shopper complete a full-screen fragrance quiz in My Profile, reveal their olfactory preferences, discover real perfumes from 10ML, and save or clear their confirmed preferences.

**Architecture:** A versioned question definition, scent vocabulary and deterministic scoring live in the API domain. An application service uses a bounded, server-side 10ML REST adapter for lookup and discovery, and saves a fragrance profile fact through the existing profile store. The web app follows the existing personal style quiz and My Profile patterns.

**Tech Stack:** Python 3.14, FastAPI, Pydantic, httpx, Tenacity (already a project dependency), pytest, Next.js 16, React 19, Motion, Vitest, pnpm.

**Spec:** [Fragrance research memo](../../memos/fragrance-personality-and-preferences.md) and [interactive fragrance quiz](../../../.superpowers/brainstorm/13898-1797730380/content/fragrance-quiz-wireframes-v1.html). The mockup defines the question copy, selections and layout. The memo defines the recommendation heuristic, source requirements and selected provider.

**Foundation:** Build from a branch that contains the onboarding and My Profile work and the personal style quiz (`feat/style-quiz`, inspected at `eac713f`). The paths below are relative to that branch's root. Rebase the implementation plan against the merged version of those features before starting. Use a dedicated worktree at execution time.

**Scope decision for review:** This plan delivers the complete quiz, saved preferences, and real sample suggestions with linked 10ML attribution. Personalized fragrance conversation and Shopify purchase discovery are a second independently testable milestone (see follow-on at the end). That lets the quiz ship and be evaluated even when retailer coverage is incomplete.

## Global Constraints

- Seven questions, in the mockup order. Favorites and exclusions are optional, with up to three selections. Questions 2–5 require 1–3 selections, and question 6 requires one selection. Questions 2–6 allow an exclusive `unsure` choice.
- Fragrance-free is exclusive with individual exclusions. An explicitly liked scent cannot also be avoided. Search results identify the house, name, concentration and edition where available. A custom favorite remains unverified until a shopper chooses a specific catalog record.
- Use broad Fresh, Floral, Amber and Woody affinities, with specific notes and accords underneath. The scores are preference affinities derived from answers. They represent no measured personality or chemical composition.
- Rank on the server with weights 40/30/15/10/5 for favorites, selected scents, mood/impression, occasion and projection. Omit unanswered signals and retain unknown product data. No LLM call is required by the quiz path.
- 10ML is the selected provider. Use `https://mcp.10ml.com/api/v1` with `format=detailed`, and show linked credit `Data: 10ML Fragrance Index` where its data appears. [Provider documentation](https://10ml.com/perfume-api). No bulk import is required for this milestone. Confirm expected usage before a later large catalog synchronization.
- 10ML publishes no fixed rate limit or request quota. Its [fair-use terms](https://mcp.10ml.com/terms) ask consumers to cache and pace requests and contact the provider before heavy usage. Live REST responses advertise `Cache-Control: public, max-age=300`. Search pages allow up to 20 entries and similarity pages up to 15. These provider limits are distinct from the application's own lower request and concurrency caps.
- Use Tenacity for transient HTTP failures, with an eight-second overall discovery deadline inclusive of backoff and retries, at most two attempts per logical catalog call, and at most three simultaneous upstream requests. Honor `Retry-After` and return partial or unavailable results if waiting would exceed the deadline.
- Send only perfume names, houses, fragrance IDs or selected scent/occasion search terms to 10ML. Keep shopper identifiers and the complete profile internal. Use synthetic minimal payloads for unit tests.
- Only confirmation changes persisted preferences. Preview, failure, exiting and abandoned retakes preserve the saved fact. Clear removes the fragrance fact and account forget removes it with the other facts. An older profile without this field remains valid.
- Use the approved duotone cherry for Fruit and capped perfume bottle for My Fragrance. Keep the quiz available from My Profile independently of onboarding. Reuse existing Motion presets and accessible modal, button, loading, focus and reduced-motion behavior.
- Follow the existing domain/application/infrastructure layer contracts. Use `uv run --locked pytest`, `just lint-imports`, and `pnpm --dir apps/web vitest run` for tests.

## Review Focus

- A favorite can be absent or ambiguous (especially flankers and concentrations). The component must display alternatives and support an unresolved name without imputing notes (Tasks 1–3, 6).
- A provider outage after a shopper answers the quiz must still permit saving their preferences (Tasks 3–4, 6).
- Fragrance-free, unknown preferences and exclusions must produce honest empty results when applicable (Tasks 1, 3, 6).
- An old or malformed client payload must return a validation error before any upstream call or save (Tasks 1, 4–5).
- Concurrent or repeated client requests must preserve the preceding confirmed profile on failure; delayed search responses must not overwrite newer ones (Tasks 4, 6–7).

## Task 1 — Fragrance quiz definition and preference vocabulary

**Files:** Create `packages/api/src/coolhunter_api/domain/fragrance.py`, `packages/api/src/coolhunter_api/domain/fragrance_quiz.py`, `packages/api/tests/test_fragrance_quiz.py`. Modify `packages/api/src/coolhunter_api/platform/errors.py`.

**Interfaces:** `FRAGRANCE_QUIZ_VERSION = 1`, `FRAGRANCE_QUIZ: FragranceQuizDefinition`, `FragranceAnswers(version: int, favourites: tuple[Favorite, ...], notes: tuple[str, ...], moods: tuple[str, ...], impressions: tuple[str, ...], occasions: tuple[str, ...], projection: str, avoids: tuple[str, ...])`, `Favorite(provider_id: str | None, label: str)`, `validate_answers(answers: FragranceAnswers) -> FragranceAnswers`, `derive_affinities(answers: FragranceAnswers, favorites: tuple[FragranceProfile, ...]) -> FragrancePreferences`. `FragrancePreferences` contains the four sorted family affinities, title, and original answers. `InvalidFragranceQuiz` is a 422 application error. In `domain/fragrance.py` define `FragranceProfile(id: str, house: str, name: str, concentration: str | None, family: str | None, accords: tuple[str, ...] | None, key_notes: tuple[str, ...] | None, pyramid: NotePyramid | None, occasions: tuple[str, ...] | None, projection: int | None, longevity: int | None, character: str | None, source_url: str | None)`, with `NotePyramid(top, heart, base)` using nullable string tuples.

Use frozen Pydantic types and `extra="forbid"`. `Favorite.label` is a display string bounded to 120 characters. Provider IDs are bounded strings up to 120 characters, with no URL or path separators. A provider ID uniquely identifies the selected catalog record. Validate all field choices against the catalog below. Definition question objects contain id, title, hint, min/max choices, options with id/label/description, and whether unsure is supported. The favorites question uses a search widget.

| Question id | Choices (stable IDs) | Limit |
|---|---|---|
| `favourites` | 10ML results or custom name | 0–3 |
| `notes` | `citrus`, `green`, `water`, `floral`, `fruit`, `woods`, `moss`, `sweet`, `spice`, `smoke`, `musk`, `unsure` | 1–3 |
| `moods` | `fresh`, `calm`, `comfort`, `confident`, `sensual`, `curious`, `nostalgic`, `unsure` | 1–3 |
| `impressions` | `approachable`, `refined`, `understated`, `bold`, `mysterious`, `glamorous`, `unsure` | 1–3 |
| `occasions` | `everyday`, `work`, `evening`, `date`, `special`, `home`, `unsure` | 1–3 |
| `projection` | `close`, `moderate`, `prominent`, `unsure` | 1 |
| `avoids` | Same eleven scent options as notes, plus `no-fragrance` | 0–3 |

Use the mockup's complete option labels and scent examples. Keep a single explicit vocabulary map from provider notes and accords to quiz tags. For v1 use the groups below, comparing exact normalized terms (casefold, trim, normalize spaces and diacritics). Unknown labels remain unknown. Mood and impression tag lists reproduce the mockup, with `bold` mapped to smoke, spice and sweet to keep a valid vocabulary.

| Tag | Representative provider terms | Broad family |
|---|---|---|
| citrus | citrus, bergamot, orange, lemon, grapefruit, mandarin | Fresh |
| green | green, herbal, aromatic, lavender, grass, basil, sage | Fresh |
| water | aquatic, marine, mineral, sea salt, flint, ozonic | Fresh |
| floral | floral, white floral, rose, jasmine, orange blossom, iris | Floral |
| fruit | fruit, fruity, pear, peach, apple, cherry, pineapple, fig, berries | Floral |
| woods | woody, woods, cedar, cedarwood, sandalwood, guaiac wood, oud | Woody |
| moss | mossy, earthy, oakmoss, vetiver, patchouli | Woody |
| sweet | sweet, amber, vanilla, gourmand, caramel, tonka bean, benzoin | Amber |
| spice | spicy, warm spicy, fresh spicy, pepper, cardamom, cinnamon | Amber |
| smoke | smoky, leather, leathery, incense, tobacco, boozy, rum | Woody |
| musk | musk, musky, powdery, clean, ambrette, aldehydic | Floral |

Family scores distribute weights 40, 30 and 15 across the family evidence from verified favorites, explicit likes and mood/impression respectively. Split each weight evenly across its mapped evidence, normalize active weights to 100, sort descending then fixed order Fresh/Floral/Amber/Woody. Show up to two leading families with share at least 20%, otherwise the highest. Zero evidence produces “Still exploring”; fragrance-free produces “Fragrance-free” and zero family values. The numbers are heuristic affinities.

- [ ] Write failing tests for definition order and caps, all-unanswered required questions, exclusive unsure and fragrance-free, duplicate favorite ID, duplicate options, unknown IDs, version mismatch, liked/avoided contradiction, and an empty optional answer. Test fresh/woody affinity evidence, equal ties, zero evidence, and an unresolved favorite contributing no family weight. Assert validation rejects before preview accesses the catalog.
- [ ] Run `uv run --locked pytest packages/api/tests/test_fragrance_quiz.py -q` and verify failures.
- [ ] Implement the profile type, definition, validation, explicit vocabulary and `derive_affinities` using the defined evidence normalization.
- [ ] Re-run the domain tests and `just lint-imports`.
- [ ] Commit with `feat: define fragrance quiz preferences`.

## Task 2 — 10ML catalog adapter

**Files:** Create `packages/api/src/coolhunter_api/infrastructure/tenml_catalog.py`, `packages/api/tests/test_tenml_catalog.py`. Modify `packages/api/src/coolhunter_api/application/ports.py`, `packages/api/src/coolhunter_api/container.py`, `packages/api/src/coolhunter_api/platform/settings.py`. Follow existing Tenacity and sanitized error patterns in `infrastructure/serpapi.py` and `infrastructure/thumbnails.py`.

**Interfaces:** Consume `FragranceProfile` and `NotePyramid` from Task 1. `FragranceCatalog` protocol defines `async search(query: str | None = None, accord: str | None = None, occasion: str | None = None, *, limit: int = 15) -> tuple[FragranceProfile, ...]`, `async lookup(provider_id: str, *, label: str | None = None) -> FragranceProfile | None`, and `async similar(profile: FragranceProfile, *, limit: int = 10) -> tuple[FragranceProfile, ...]`. `TenMLCatalog` implements the port with injected `httpx.AsyncClient`; `FragranceCatalogUnavailable` is an upstream error. Provider identity and evidence are preserved in each returned profile. Add `tenml_api_url` with the default above and an 8-second request budget for the service in Task 3.

Contract verified against the live API during planning:

- `GET /perfumes?q=...&limit=...&format=detailed` searches names; a single `accords=` or `occasion=` parameter retrieves candidates. Results are in `results`; the search response may include unrelated/relaxed entries, so validate locally. Max limit is 20. Detailed results include concentration, pyramid and performance if supplied.
- `GET /perfumes/{id}?format=detailed` gives `found`, `exact`, and `perfume`. Live integration found that the endpoint returns 404 for the Terre d’Hermès ID despite that ID appearing in search results. For selected favourites, use one detailed search by the saved house/name label (up to 20 records) and require the exact matching provider ID. Direct ID lookup remains available when no label exists. Missing or uncovered results yield `None`; never substitute a different concentration or flanker.
- `GET /similar?perfume=<name>&house=<house>&limit=...&format=detailed` gives `target` and `results` with nested `perfume` objects. A live test using a Terre d'Hermès ID as `perfume` returned no matches despite documented ID support, while name/house worked. Require the returned target ID to match the selected favorite. A mismatched target contributes no results. Max limit is 15.
- Normalize the provider's uppercase concentrations and preserve absent fields as `None`. No fabricated strength, exact identity or projection. Use safe HTTPS links under `10ml.com` from the provider's `try` link; fallback to the linked provider attribution page when unavailable.

**Retry and caching policy:**

- Use one `AsyncRetrying` loop for each logical GET request in the adapter. Use `stop_after_attempt(2)`, `reraise=True` and exponential backoff with jitter (`wait_exponential_jitter(multiplier=0.5, max=2)`). Limit each HTTP attempt to two seconds wall-clock; bound the complete adapter operation to eight seconds and let the discovery service's shared deadline cancel pending operations sooner. The singleton adapter shares a three-slot upstream request semaphore across all calls in the same process, releasing a slot while waiting to retry. This is a local concurrency cap, not a deployment-wide quota.
- Retry connection failures, transient read/write/network/protocol errors, attempt timeouts, HTTP 408, 429, 500, 502, 503, 504 and 520–524. Classify upstream status before decoding JSON. A typed transient exception carries status and a parsed `Retry-After` duration when provided. Authentication failures, other permanent HTTP statuses, malformed successful responses, unknown IDs and legitimate empty results do not enter the retry loop.
- For 429/503, parse `Retry-After` as delta-seconds or an HTTP date. Wait at least that long even when it exceeds the jittered delay. If the indicated wait plus the next attempt cannot fit within the remaining deadline, return `FragranceCatalogUnavailable` immediately. Track the provider's cooldown across calls handled by the same adapter instance so queued requests do not circumvent it. An interrupted call exits promptly and does not start another attempt.
- Cache successfully decoded normalized search, similarity and lookup responses for up to 300 seconds, respecting shorter upstream `max-age` or `no-store`. Use a bounded in-process cache of 2,000 entries on the singleton adapter keyed by endpoint and normalized request parameters, with in-flight coalescing for identical requests. This reuses successful favorite lookups between preview and confirm. Successful empty responses may also be cached. Do not cache 429s, transport failures or invalid data. Keep cache hits, request attempts, status and latency observable without logging names or queries. Shared Redis caching can follow if traffic warrants it.

- [ ] Write synthetic httpx mock-transport tests for detailed name search, exact ID lookup, miss, relaxed search, ambiguous lookup ID, nested similarity results, mismatched target, absent performance/pyramid fields, and malformed JSON. Add `test_retries_transient_transport_error_then_succeeds`, `test_retries_503_then_succeeds`, `test_retry_after_seconds_and_http_date_are_respected`, `test_long_retry_after_returns_unavailable_without_retry`, `test_retry_exhaustion_only_two_attempts`, `test_permanent_error_does_not_retry`, `test_timeout_and_cancellation_bound_retry_and_backoff`, `test_retry_after_blocks_queued_requests`, `test_cache_reuses_success_until_expiry`, `test_cache_respects_no_store`, `test_identical_in_flight_calls_share_request`, and `test_failure_is_not_cached`. Use an injected or monkeypatched Tenacity sleep and clock in tests to verify waits without real delays. Assert query escaping, request limits, and no identifiers other than fragrance references.
- [ ] Run `uv run --locked pytest packages/api/tests/test_tenml_catalog.py -q` and verify failures.
- [ ] Implement the port, adapter, retry and cache policy, error mapping and container provider. Keep HTTP requests, Tenacity and provider-specific parsing in infrastructure. Map exhausted or permanent upstream failures to a typed unavailable error using the existing sanitized error helper, and keep legitimate empty results distinct.
- [ ] Re-run adapter/domain tests and `just lint-imports`.
- [ ] Commit with `feat: integrate the 10ML fragrance catalog`.

## Task 3 — Deterministic fragrance recommendations

**Files:** Create `packages/api/src/coolhunter_api/domain/fragrance_ranking.py`, `packages/api/src/coolhunter_api/application/fragrance_discovery.py`, `packages/api/tests/test_fragrance_ranking.py`, `packages/api/tests/test_fragrance_discovery.py`.

**Interfaces:** `rank_fragrances(answers: FragranceAnswers, favorites: tuple[FragranceProfile, ...], candidates: tuple[FragranceProfile, ...]) -> tuple[FragranceMatch, ...]`; `FragranceMatch` contains `fragrance: FragranceProfile`, `score: float`, `reasons: tuple[str, ...]`; `FragrancePreview(preferences: FragrancePreferences, matches: tuple[FragranceMatch, ...], availability: Literal["ready", "partial", "unavailable"])`; `FragranceDiscovery(catalog: FragranceCatalog)` exposes `async preview(answers: FragranceAnswers) -> FragrancePreview`, `async search_favorites(query: str) -> tuple[FragranceProfile, ...]`.

Candidate retrieval is bounded per preview: up to three selected verified favorite lookups, up to three similarity searches, up to three single-accord searches based on explicit likes (or derived goals if the likes are unsure), and at most one general fallback when the shopper has only occasion preferences or is exploring. This is at most ten logical requests or twenty HTTP attempts in the worst case, with cache hits and the deadline reducing actual traffic. Request at most 15 detailed entries per search, deduplicate by provider ID, cap the pool at 100, use at most three concurrent calls and enforce the total 8-second deadline including retries and waiting for semaphore slots. No query when fragrance-free. Search favorites with a 2–120 character validated query and at most ten results. On partial failure keep completed records and mark the preview partial; an outage still returns the local preference result with a catalog-unavailable notice. No additional retry loop at discovery or route level. No persistent full-catalog replica.

For ranking, derive tags from accords and the disclosed note pyramid/key notes using Task 1's mapping. Use overlap of preferred tags with candidate tags for favorites, direct likes and mapped goals. Occasion mapping: daytime/casual → everyday, office → work, evening → evening, date night → date, special occasion → special. `home` is unknown unless supplied. Projection mapping for this MVP is 1–2 close, 3 moderate, 4–5 prominent on the provider's scale; other values are unknown. Catalog values are estimates. Use fraction of desired tags matched as each component's 0–1 score. Exact projection band is 1, another known band 0, unknown omitted. Include only answered signals with known candidate data in the weighted denominator. A candidate with no comparable evidence has no positive score. Exclude explicitly avoided scent tags and selected favorite IDs. If fragrance-free, return no matches. Preserve unknown data, no assurance an avoided note is absent. When an avoidance is set and a candidate has neither accord nor note data, omit it. Return top 3 with positive scores or, if no preferences, label up to three general results as discovery options. Break ties by house/name/concentration/ID. Explain matching evidence from the actually matched signals.

- [ ] Add failing ranking tests for a weighted citrus/woody match, dominance of direct/favorite signals over mood, an exact favorite exclusion, avoided smoke, unknown projection not scoring zero, unmapped tags and unknown avoidance evidence, deterministic ties, fragrance-free, no matches, and explanations containing only matched evidence. Add discovery tests asserting favorite resolution, capped/de-duplicated candidate pool, at most ten logical calls, maximum of three simultaneous calls, total timeout including queued work and retries, cancellation of unfinished work, partial failure and outage fallback without false matches.
- [ ] Run `uv run --locked pytest packages/api/tests/test_fragrance_ranking.py packages/api/tests/test_fragrance_discovery.py -q` and verify failures.
- [ ] Implement the ranker and discovery service. Keep provider-independent scoring separate from upstream retrieval. Return honest partial, empty and unavailable states and retain the local profile.
- [ ] Re-run all fragrance tests and `just lint-imports`.
- [ ] Commit with `feat: rank fragrances by olfactory preferences`.

## Task 4 — Persist the confirmed fragrance profile

**Files:** Modify `packages/api/src/coolhunter_api/domain/profile.py`, `packages/api/src/coolhunter_api/application/profile_settings.py`, `packages/api/src/coolhunter_api/infrastructure/stylist.py`, `packages/api/src/coolhunter_api/entrypoints/shopper_graph.py`, `packages/api/src/coolhunter_api/infrastructure/shopper_agent.py`, `packages/api/src/coolhunter_api/container.py`. Create `packages/api/src/coolhunter_api/application/fragrance_quiz.py`, `packages/api/tests/test_fragrance_quiz_service.py`. Extend existing `test_profile.py`, `test_profile_settings.py`, `test_forget_me.py`, `test_stylist.py` and `test_shopper_agent.py`.

**Interfaces:** `FragranceFact(version: int, confirmed_at: AwareDatetime, preferences: FragrancePreferences)`; `Profile.fragrance: FragranceFact | None = None`; register the `fragrance` fact for set, forget, emptiness and staleness (no expiry). `FragranceView` mirrors confirmed preferences and timestamp; `ProfileView.fragrance: FragranceView | None`. `FragranceQuiz(profiles: ProfileStore, clock: Clock, discovery: FragranceDiscovery)` exposes `definition()`, `async search_favorites(query: str)`, `async preview(answers: FragranceAnswers)`, `async confirm(user_key: str, answers: FragranceAnswers) -> FragranceView`, and `async clear(user_key: str) -> None`.

Confirm validates and recomputes preferences from accepted answers and resolved favorite evidence server-side. Resolve up to three favorites within a shared eight-second deadline, normally from the five-minute provider cache warmed by preview. Save raw named preferences, favorite identities and derived affinities; recommendation results, retail offers and temporary errors are ephemeral. If 10ML cannot resolve favorites on confirm, retain the chosen IDs and labels and derive from the remaining evidence. Load and update the latest profile after external lookups, preserving its other facts; follow the existing profile store mutation mechanism. Do not put provider responses or raw quiz payloads into automated Stylist context during this milestone. Register fragrance-specific forgotten phrases and update the optional fact treatment in all-kind forget logic.

- [ ] Write failing tests for old JSON without fragrance, round-trip, nonempty status, no staleness, confirming/clearing one fact, confirm replacing only fragrance, invalid confirm preserving the previous value, preview never saving, partial/outage confirmation still saving preferences, clear idempotence, account forget and named forget. Test that a concurrent update made while lookup is in flight is present after confirmation.
- [ ] Run relevant profile/service tests to verify failures.
- [ ] Implement the new fact and service using the existing StyleQuiz and ProfileSettings patterns. The sole durable change is when confirmation saves the new fact. No migration of JSONB is needed.
- [ ] Re-run the profile, forget, shopper-agent and fragrance tests plus `just lint-imports`.
- [ ] Commit with `feat: save fragrance preferences on the profile`.

## Task 5 — Signed-in fragrance quiz endpoints

**Files:** Modify `packages/api/src/coolhunter_api/entrypoints/profile_api.py`, `packages/api/src/coolhunter_api/entrypoints/shopper_api.py`, `packages/api/tests/test_shopper_api.py`. Create `apps/web/app/api/profile/fragrance-quiz/route.ts`, `apps/web/app/api/profile/fragrance-quiz/preview/route.ts`, `apps/web/app/api/profile/fragrance-quiz/favorites/route.ts`, `apps/web/lib/fragrance-quiz.ts`, `apps/web/tests/fragrance-quiz.test.ts`. Modify `apps/web/lib/profile.ts` and `apps/web/lib/profile-server.ts`.

**Interfaces:** Under `/v1/profile/fragrance-quiz`, implement GET definition, GET `/favorites?q=...`, POST `/preview` and PUT base taking `FragranceAnswers`, DELETE base returning 204. All use the signed-in user dependency and existing problem responses. The web app exposes the same suffixes under `/api/profile/fragrance-quiz` via the existing backend proxy. Responses are parsed into TypeScript equivalents of Tasks 1–4. `fragranceQuizApi` exposes `definition`, `searchFavorites`, `preview`, `confirm`, `clear`. `getFragranceQuizDefinition()` loads signed-in definitions server-side as the style quiz does.

- [ ] Write failing API tests for authentication on every endpoint, definition/version, bounded favorite queries, malformed/oversized payload 422 before upstream call, successful preview and confirm, two users isolated, catalog failure and clear. Tests stub the port. Write web parser tests for nullable provider fields, malformed payloads, old profile responses without fragrance and request method/body/URL.
- [ ] Run `uv run --locked pytest packages/api/tests/test_shopper_api.py -q -k fragrance` and `pnpm --dir apps/web vitest run tests/fragrance-quiz.test.ts` to verify failures.
- [ ] Implement routes, Wiring/container binding, typed proxy and response parsers. Use a versioned definition and validated `FragranceAnswers` throughout. Favorite searches need no persisted profile mutation.
- [ ] Run the same tests plus web profile parser tests and `just lint-imports`.
- [ ] Commit with `feat: expose fragrance quiz endpoints`.

## Task 6 — Full-screen game-like quiz

**Files:** Create `apps/web/app/profile/fragrance-quiz/page.tsx`, `apps/web/lib/fragrance-quiz-controller.ts`, `apps/web/lib/use-fragrance-quiz.ts`, `apps/web/components/fragrance-quiz/fragrance-quiz-flow.tsx`, `question-step.tsx`, `favorite-search.tsx`, `result-reveal.tsx` and `fragrance-icons.tsx` in that component directory. Create `apps/web/tests/fragrance-quiz-controller.test.ts`, `apps/web/tests/fragrance-quiz-flow.test.ts` following existing style quiz tests.

**Interfaces:** `FragranceQuizController` exposes state, subscribe/dispose, toggle, search, addCustomFavorite, selectFavorite, next/back, review, exit and confirm. Its dependencies accept the typed client functions from Task 5. Use the style quiz controller's phase, busy, error and disposal conventions. Keep query results and draft answers local until confirmation. Debounce favorite lookup at 600 ms and send at most 8 lookups a minute (the ninth waits for the minute to end, then a fresh minute starts), abort or ignore stale responses on a changed query, clear results when below two characters, and support explicit retry and add-name. Render concentrations and houses in each search result; selecting the same provider ID twice is refused, custom additions are labelled unverified. Enable skip on the optional questions and require an answer or exclusive unsure on required questions. Display live selection counts and progress. If the shopper changes a previously liked note, ensure the same note is not kept as an avoidance.

Render the exact mockup Q1–Q7 with the existing full-screen layout, Motion transitions and iconography. Use original cherry and capped bottle SVGs from the wireframe alongside Phosphor-style approved motifs and visible labels. The result displays broad family affinities, selected notes and occasions, up to three real matches (house/name/concentration, mapped reasons, disclosed notes, sample exploration link where available) and linked 10ML credit. With insufficient signals or provider outage, show the corresponding honest discovery/availability state and keep Confirm enabled. A fragrance-free result contains no suggestions. Explain that a sample worn on skin is the best way to assess fit. Review answers from result and confirm before returning to My Profile. Exit confirmation discards the draft only.

- [ ] Write failing controller tests for required/optional limits, fourth selection, exclusive choices, removing a conflicting avoid, stale asynchronous search, custom names, selected variants, every navigation path, preview retry, outage still confirmable, double confirm and disposal. Add rendering assertions for capped bottle/cherry, text labels, loading/empty/unavailable states, linked attribution for each 10ML surface, and visible profile summary without fabricated percentages for zero evidence.
- [ ] Run `pnpm --dir apps/web vitest run tests/fragrance-quiz-controller.test.ts tests/fragrance-quiz-flow.test.ts` and verify failures.
- [ ] Implement the screen/controller and route, reusing profile modal, motion and accessibility primitives. Render safe labeled fallback if a motif is absent. A failed save preserves the draft and offers retry.
- [ ] Re-run tests and `pnpm --dir apps/web lint`.
- [ ] Commit with `feat: add the fragrance quiz experience`.

## Task 7 — My Profile entry point and end-to-end verification

**Files:** Modify `apps/web/components/profile/profile-page.tsx`, `apps/web/lib/profile-summary.ts`, `apps/web/lib/profile-controller.ts`, `apps/web/lib/profile-edits.ts`, `apps/web/lib/routes.ts`, `apps/web/components/profile/icons.tsx`; create `apps/web/components/profile/fragrance-row-actions.tsx` and extend `apps/web/tests/profile-page.test.ts` and the existing profile controller tests. Update `GLOSSARY.md` and create an ADR under `docs/adr/` describing the selected source, storage, and ranking rules. Update profile/privacy information as applicable for the new preference and provider lookup.

- [ ] Write failing UI tests for the new My Fragrance row (empty CTA, saved title/notes/occasions, fragrance-free, retake, clear only fragrance, old profile response), and the route linking to `/profile/fragrance-quiz`. Assert clear confirmation and failed clear retain the old view.
- [ ] Run relevant web test files with `pnpm --dir apps/web vitest run tests/profile-page.test.ts` and verify failures.
- [ ] Implement row, summary, clear/retake actions and route. Add domain glossary and ADR. Disclose that scent search terms are sent to 10ML. Retain linked attribution at the saved-favorite display when it uses catalog data.
- [ ] Run full gates `uv run --locked pytest`, `just lint-imports`, `pnpm --dir apps/web lint`, `pnpm --dir apps/web test`, `pnpm --dir apps/web build`. In development, manually complete the quiz on mobile and desktop, search and select Terre d'Hermès EDT and an ambiguous flanker, add an unknown name, test fragrance-free, clear and retake, and simulate 10ML unavailability. Check keyboard navigation and reduced motion. Use the live API sparingly and unit-test with synthetic responses.
- [ ] Document real coverage and gaps (especially Chance Eau Tendre), confirm the MVP with the user and commit as `feat: add My Fragrance to the shopper profile`.

## Follow-on milestone — Stylist and merchant offers

Once the quiz is working, implement a separate plan for using the confirmed profile in fragrance discovery during chat and connecting specific identities to merchant offers. Scope includes both normal routed Finder and model-led ShopperTools entry points, fragrance-specific request parsing and explicit preference overrides, and the existing Shopify cache policy. A fragrance request should bypass clothing size, seasonal palette and saved clothing gender filters. Normalize brand/name/concentration/edition before matching to merchant listings. Keep real sample and travel-size offers distinct. Current merchant coverage for fragrances still needs a live spike across target countries. The existing 10ML discovery service and saved preference fact provide the shared deterministic ranking interface for that milestone.
