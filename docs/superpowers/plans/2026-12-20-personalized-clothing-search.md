# Personalized Clothing Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable useful Shopify garment searches from minimal information, progressively collect confirmed clothing preferences, personalize retrieval and ranking, and present independently paginated results beside the chat.

**Architecture:** Keep the existing LangGraph ReAct-style Shopper and its shared profile store. Typed application services handle profile enrichment, request resolution, catalog search and ranking. An owned search reference connects a conversation button to a responsive results workspace, with direct backend pagination.

**Tech Stack:** Python 3.14, Pydantic, LangGraph, SQLAlchemy/Postgres, Shopify UCP MCP, FastAPI, Next.js, React, assistant-ui, Motion 15, Phosphor/Tabler, Vitest, pytest.

**Spec:** [Personalized search and progressive profile enrichment](../specs/2026-12-20-personalized-search-design.md), Milestone 1; [issue #69](https://github.com/ernestomancebo/coolhunter/issues/69). Milestone 2 gets a separate plan.

## Global Constraints

- Deliver Milestone 1 as three pull requests, in order: (A) Task 1; (B) Tasks 2–5; (C) Tasks 6–7, then Task 8 verification on the last. Each leaves master releasable. The model-led agent (`agent_enabled`) is assumed on in staging and production, and its LangGraph store is the production profile store.
- Rollback: `Profile` is `extra="forbid"`, so a version that predates `clothing_preferences` cannot load a profile that has it. PR A relaxes unknown top-level keys on read for future rollbacks; the ADR in Task 8 records that rolling back below PR A fails for users who saved a preference.
- Use the `superpowers:using-git-worktrees` skill at execution time and branch `feat/personalized-clothing-search` from the latest agreed master, carrying this spec and plan. Preserve unrelated changes in the primary checkout.
- Search as soon as a garment description and destination country are available. Ask at most one relevant missing detail after results. Only required information can defer a search.
- Existing explicit requests and known size, budget, and availability constraints precede optional preference guidance. Seasonal colour compatibility remains a rank signal; preferred colours and seasonal harmony are independent.
- Persist explicitly stated personal facts, with confirmation timestamps; temporary and third-party requests remain conversational. Quiz scores are preserved and keep their versioned answers.
- Existing default agent budget is four tool calls per turn. The new pagination endpoint invokes the finder directly and does not run the model.
- Retain Shopify's existing 24-candidate provider page, bounded catalog calls, 8-second catalog deadline, ID/reference storage and 300-second product detail cache. The visible grid has six cards per page; page over the ranked provider batch before requesting a subsequent batch.
- The desktop panel automatically opens on a new search or refinement; historical reference buttons open their own results. On mobile a reference opens the full-screen result view. Motion shared transitions are at most 0.4 seconds and honor reduced motion.
- Keep missing evidence neutral for soft preferences, label unverified garment attributes where necessary, and exclude known conflicts with absolute avoidances or unverified candidates when the request requires verified absence. Never invent catalog attributes.
- The fragrance quiz and existing 10ML REST adapter continue to work. Fragrance conversational tools, wardrobe capture and behavior-based learning are later milestones.
- Use existing privacy, quota, profile deletion and conversation retention paths. No raw provider catalog records in persistent history or operational traces.

## Review Focus

- Concurrent My Profile edits and chat facts, including quiz confirmation and direct preference updates, preserve both independent edits (Task 1).
- A reply after an ignored optional question or a redirected search must not be mistaken for a persistent personal fact (Task 5).
- Gift or travel searches with an explicit unisex or country override cannot overwrite the shopper's persistent department, country, size, or palette (Task 3, Task 5).
- A provider page with more than six products and an opaque next cursor does not silently skip ranked candidates or confuse the next cursor with an offset (Task 4, Task 6).
- Opening a different conversation or older search while page details are in flight cannot display stale products, auto-open historical results, or expose another shopper's reference (Task 6, Task 7).

## File map

Paths below are relative to the repository root. Backend source paths are prefixed `packages/api/src/coolhunter_api/`; backend tests live in `packages/api/tests/`.

| Area | Files and responsibilities |
| --- | --- |
| Direct clothing preference facts | New `domain/clothing_preferences.py`, extend `domain/profile.py` and `application/profile_settings.py`. Typed facts, patch semantics and effective taste view. |
| Atomic profile mutation | `application/ports.py`, `infrastructure/pg_stores.py`, `infrastructure/store_stores.py`, `infrastructure/container.py`, `testing.py`; migrate live profile writers including quiz, colour study, Stylist and shopper. |
| Profile UI | `apps/web/lib/profile.ts`, `profile-controller.ts`, `profile-summary.ts`; new `apps/web/components/profile/clothing-preferences.tsx`, integrate `profile-page.tsx`. |
| Search input and evidence | New `application/garment_search_context.py`, `domain/garment_style_match.py`; extend `domain/catalog.py`, `domain/country.py`, `application/find_products.py`, `application/ports.py`, `infrastructure/shopify_catalog.py`. |
| Progressive chat policy | New `application/profile_enrichment.py`; extend `infrastructure/shopper_agent.py`, `application/agent_prompt.txt`, `application/agent_context.py`, `entrypoints/shopper_graph.py`. |
| Referenced pages | New `application/product_search_pages.py`; extend `entrypoints/shopper_graph.py`, `entrypoints/shopper_api.py`, `container.py`, and signed-in web proxy beneath `apps/web/app/api/conversations/[id]/searches/[searchId]/pages/route.ts`. |
| Search workspace | New `apps/web/lib/search-results-controller.ts`, `apps/web/components/search-results-panel.tsx`, `apps/web/components/search-results-context.tsx`; extend `apps/web/components/conversation.tsx`, `data-parts.tsx`, `apps/web/lib/products.ts`, `motion.ts` as needed. |
| Unchanged infrastructure to reuse | `application/catalog_cache.py`, `infrastructure/redis_catalog_cache.py`, `application/search_checks.py`, `apps/web/lib/conversations.ts`, existing product lookup endpoints and profile proxy. |

## Task 1 — Confirmed clothing facts and safe profile writes

**Files:** Create `packages/api/src/coolhunter_api/domain/clothing_preferences.py`, `packages/api/tests/test_clothing_preferences.py`. Modify `domain/profile.py`, `application/ports.py`, `application/profile_settings.py`, `infrastructure/{pg_stores,store_stores,container}.py`, `testing.py`. Update profile writers in `application/{facts,colour_study,colour_study_actions,style_quiz,fragrance_quiz}.py`, `infrastructure/shopper_agent.py`, `entrypoints/shopper_graph.py`. Test `test_profile.py`, `test_pg_stores.py`, `test_agent_memory.py`, `test_profile_settings.py`.

**Interfaces:** `ClothingPreference(category, value, polarity, confirmed_at)`; categories `colour, material, silhouette, aesthetic, brand`, polarity `like, avoid, exclude`. `ClothingChoice(category, value, polarity)` is the unstamped input and `ClothingKey(category, value)` identifies a normalized choice. `ShoppingDepartment = Literal["mens", "womens", "any", "unisex"]`. `ClothingPreferences(department: ShoppingDepartment | None, department_confirmed_at: datetime | None, choices: tuple[ClothingPreference, ...])`, department `mens, womens, any, unisex`. `ClothingPreferenceChange(set_department: ShoppingDepartment | None, clear_department: bool, upsert: tuple[ClothingChoice, ...], remove: tuple[ClothingKey, ...], clear: bool)`. Key is category and normalized value, allowing one polarity for a characteristic. `apply_clothing_change(old: ClothingPreferences, change: ClothingPreferenceChange, now: datetime) -> ClothingPreferences`. `Profile.clothing_preferences` defaults to an empty value. `ProfileStore.mutate(user_key: str, change: Callable[[Profile], Profile]) -> Profile` atomically transforms the most recent profile.

- [ ] **Write failing tests** using the new types:

  ```python
  def test_direct_preferences_roundtrip_and_replace_polarity():
      profile = Profile()
      assert not profile.clothing_preferences.choices
      liked = apply_clothing_change(
          profile.clothing_preferences,
          ClothingPreferenceChange(
              upsert=(ClothingChoice(category="colour", value="Black", polarity="like"),)
          ),
          NOW,
      )
      avoided = apply_clothing_change(
          liked,
          ClothingPreferenceChange(
              upsert=(
                  ClothingChoice(category="colour", value=" black ", polarity="avoid"),
              )
          ),
          NOW,
      )
      assert [(c.value, c.polarity) for c in avoided.choices] == [("black", "avoid")]
      assert (
          Profile.model_validate(
              Profile(clothing_preferences=avoided).model_dump()
          ).clothing_preferences
          == avoided
      )


  def test_clear_preserves_quiz_and_other_facts():
      original = Profile(
          sizes={"outerwear": "M"},
          personal_style=CONFIRMED_STYLE,
          fragrance=CONFIRMED_FRAGRANCE,
          clothing_preferences=apply_clothing_change(
              ClothingPreferences(),
              ClothingPreferenceChange(
                  upsert=(
                      ClothingChoice(category="colour", value="black", polarity="like"),
                      ClothingChoice(
                          category="material", value="leather", polarity="like"
                      ),
                  )
              ),
              NOW,
          ),
      )
      cleared = original.model_copy(
          update={
              "clothing_preferences": apply_clothing_change(
                  original.clothing_preferences, ClothingPreferenceChange(clear=True), NOW
              )
          }
      )
      assert not cleared.clothing_preferences.choices
      assert cleared.personal_style == original.personal_style
      assert cleared.fragrance == original.fragrance
      assert cleared.sizes == original.sizes
  ```

  Add `test_mutate_concurrent_disjoint_facts` with two simultaneous mutations adding outerwear M and favourite black. Assert both survive in the SQL-backed and LangGraph-backed store. Include concurrent quiz confirmation and a standalone My Profile edit. Add a forget-me test that deleting the profile removes direct preferences. Add a test that a profile with an unknown top-level key still loads. Explicitly assert a legacy profile without the new field loads and an empty preference value leaves `Profile.is_empty` true. Reject invalid department, category, polarity, empty value, overlong value (120 characters) and contradictory mutation instructions. Add a replay test ensuring duplicate normalized values yield a single fact.
- [ ] Run `uv run pytest packages/api/tests/test_clothing_preferences.py packages/api/tests/test_profile.py packages/api/tests/test_pg_stores.py packages/api/tests/test_agent_memory.py -q`; expect the new tests fail for missing types/mutation.
- [ ] Implement the frozen Pydantic models and pure mutation in `domain/clothing_preferences.py`.
  - Trim/casefold normalized keys; keep human-readable names where needed (brands).
  - Reuse canonical style question IDs/labels for known vocabulary.
  - Preserve confirmation stamps on unrelated choices.
  - Support removing a single fact by key and clearing all direct facts.
- [ ] Update profile fact summary and model serialization; explicitly account for the collection's empty state in `Profile.is_empty`, and clear it via its typed change operation.
  - A collection need not be treated as a scalar Fact with a single confirmation timestamp; separate direct preferences from quiz facts, which keep their original result.
- [ ] Add `ProfileStore.mutate` to the port and implement it in the in-memory fake (`testing.py`).
  - In-memory tests serialize mutation by user.
- [ ] Implement `mutate` in the production adapters: serialize read/transform/write per user across containers using a PostgreSQL transaction-scoped advisory lock on a stable namespaced hash of user key.
  - The LangGraph store (`StoreProfileStore`) is the production adapter: hold the lock around its load/put and pass the shared SQL engine through the container.
  - Ensure failure releases the lock.
- [ ] The SQL store is secondary: read and upsert on the same locked connection.
- [ ] Use the same lock for profile deletion; perform no LLM/provider request while holding it.
- [ ] Migrate every live load-then-save call site to `profiles.mutate` (list them with `rg -n '(profiles?|_profiles)\.save\(' packages/api/src/coolhunter_api`), one commit-sized step per group below. Keep `save` for fixture/seed use (`entrypoints/conversation_eval.py`) and preserve existing confirmation and forget semantics.
- [ ] Migrate `application/facts.py`: reapply the stated facts to the latest profile inside the transform; the classification call stays outside the lock.
- [ ] Migrate `application/style_quiz.py` and `application/fragrance_quiz.py`: confirm and clear become transforms; the quiz lookup stays outside the lock.
- [ ] Migrate `application/colour_study.py` and `application/colour_study_actions.py` the same way.
- [ ] Migrate `infrastructure/shopper_agent.py` (`save_profile_fact`) and `entrypoints/shopper_graph.py` (forget-request, ask-country and the final save).
- [ ] Confirm with `rg` that no live call site outside seed/fixture code still uses `save` for a read-modify-write.
- [ ] Extend `ProfileView.clothing_preferences` and `ProfileChange.clothing_preferences` (optional patch) in `application/profile_settings.py`, return server state from `change` using `mutate`. Update `_view`, joined timestamp behavior and profile route tests, including old request bodies without the patch. Validate at the authenticated PATCH boundary.
- [ ] Run the new/modified backend tests above plus `uv run pytest packages/api/tests/test_profile_settings.py packages/api/tests/test_shopper_agent.py packages/api/tests/test_style_quiz_service.py packages/api/tests/test_fragrance_quiz_service.py packages/api/tests/test_facts.py packages/api/tests/test_shopper_graph.py -q`. Use existing PostgreSQL integration test setup for live concurrency tests and exercise two application instances sharing the database. Expect pass.
- [ ] Commit only Task 1 changes as `feat: persist confirmed clothing preferences and merge profile edits`.

## Task 2 — Inspect and edit clothing preferences in My Profile

**Files:** Modify `apps/web/lib/{profile,profile-controller,profile-summary}.ts`, `apps/web/components/profile/profile-page.tsx`, create `apps/web/components/profile/clothing-preferences.tsx`. Test `apps/web/tests/{profile,profile-controller,profile-page,profile-routes}.test.ts` and `profile-fixture.ts`.

**Interfaces:** Consume Task 1 `clothing_preferences` view/patch. In `profile.ts`, add `ClothingPreference`, `ClothingPreferences`, `ClothingPreferenceChange` matching the wire model; `parseClothingPreferences(raw: unknown): ClothingPreferences`, `ProfileController.changeClothingPreferences(change: ClothingPreferenceChange): void`. The existing authenticated PATCH route transports the patch.

- [ ] Write failing parser, controller and component tests:

  ```typescript
  expect(parseProfile({...legacyProfile, clothing_preferences: undefined}).clothing_preferences.choices).toEqual([]);
  expect(parseProfile(withBlackPreference).clothing_preferences.choices[0].value).toBe("black");
  // Controller writes an explicit department and removes one chosen key.
  expect(patch.mock.calls.at(-1)?.[0]).toEqual({clothing_preferences: {remove: [{category:"colour", value:"black"}]}});
  expect(rendered).toContain("Black");
  expect(rendered).toContain("Leather");
  expect(rendered).toContain("Clear preferences");
  ```

  Cover invalid parser values, failed save restoring server state, and clearing direct preferences while the My Style quiz summary remains. Adapt existing test fixtures.
- [ ] Run `cd apps/web && pnpm test tests/profile.test.ts tests/profile-controller.test.ts tests/profile-page.test.ts tests/profile-routes.test.ts`; expect failure on the new fields/actions.
- [ ] Add a compact editable preferences section in My Profile using the existing profile row, tag and picker patterns, with a shopping department choice, grouped liked and avoided/excluded tags, add/edit/remove action, and confirmed clear control.
  - Keep quiz retake/clear controls separate.
- [ ] Use the existing controller queue; send deltas rather than replacing the complete snapshot.
- [ ] Omitted new response field parses as empty for rolling deployments.
- [ ] Run the targeted tests and `pnpm lint` in `apps/web`; expect pass. Commit as `feat: display and edit confirmed clothing preferences`.

## Task 3 — Resolve contextual search inputs and currency

**Files:** Create `packages/api/src/coolhunter_api/application/garment_search_context.py`, `packages/api/tests/test_garment_search_context.py`. Modify `domain/country.py`, `domain/catalog.py`, `application/ports.py`, `application/find_products.py`, `infrastructure/shopify_catalog.py`, `infrastructure/shopper_agent.py` (typed search tool boundary). Test `test_find_products.py`, `test_shopify_catalog.py`, `test_shopper_agent.py`.

**Interfaces:** Define the application-independent `GarmentRequest` in `domain/catalog.py` so both domain matching and application search can consume it. `GarmentRequest` (only `description` is required; scalars default to `None`, tuples to `()`, flags to `False`, `scope` to `"self"`): `(description: str, garment_class: str | None, colour: str | None, department: ShoppingDepartment | None, sizes: tuple[str, ...], country: str | None, currency: str | None, max_price: Decimal | None, mode: Literal["exact", "style"] | None, scope: Literal["self", "other"], exclusions: tuple[ClothingKey, ...], verified_exclusions: bool, more: bool = False)`. Preserve the existing `Intent`/ `SearchAsk` entry point through a typed conversion; `resolve_garment_search(request: GarmentRequest, profile: Profile, last: LastSearch | None) -> ResolvedGarmentSearch | NeedCountry | NeedQuery | NeedCurrency`. `ResolvedGarmentSearch(query: str, filters: CatalogFilters, request: GarmentRequest)`. Move `NeedCountry`, `NeedQuery`, `LastSearch` into `application/garment_search_context.py` alongside new `NeedCurrency`, retaining their existing import surface via re-exports from `find_products.py`. `LastSearch(query: str, filters: CatalogFilters, cursor: str | None, request: GarmentRequest | None = None)` remains backward compatible. `usual_currency(country: str) -> str | None`, reusing the existing CLDR-based country/currency values via a shared data source or matching backend registry.

- [ ] Write failing tests. Use existing `_profile`, `_find`, `FakeCatalog` and test fixtures.

  ```python
  assert (
      resolve_garment_search(GarmentRequest(description="jacket"), Profile(), None)
      == NeedCountry()
  )
  assert (
      resolve_garment_search(
          GarmentRequest(description="jacket"), canada, None
      ).filters.country
      == "CA"
  )
  assert (
      resolve_garment_search(
          GarmentRequest(description="jacket"), canada, None
      ).filters.currency
      == "CAD"
  )
  assert (
      resolve_garment_search(
          GarmentRequest(description="jacket"), canada_with_usd, None
      ).filters.currency
      == "USD"
  )
  assert (
      resolve_garment_search(
          GarmentRequest(
              description="jacket", department="unisex", scope="other", country="GB"
          ),
          canada_mens_medium,
          None,
      ).filters.gender
      == "Unisex"
  )
  ```

  Cover EUR with no country requiring destination, standalone currency context without a price cap, ambiguous price currency, explicit size/price/colour overrides, explicit `any` department suppressing saved gender, and a gift search suppressing personal size, style, palette and budget defaults while retaining destination/currency if useful. A "more" continuation keeps the recorded query, filters and cursor; refinement resets the cursor. Test US and Canadian defaults and an explicitly chosen foreign currency. Assert the wire Shopify payload includes currency context independently of price.
- [ ] Run `uv run pytest packages/api/tests/test_garment_search_context.py packages/api/tests/test_find_products.py packages/api/tests/test_shopify_catalog.py -q`; expect failures on new inputs.
- [ ] Implement typed resolution in `application/garment_search_context.py`, with request override > direct shopping department > existing gender mapping.
  - Use current explicit constraints first, saved personal facts second for self searches, and safe default currency only when no known currency.
- [ ] Preserve country inference from a single-country currency and distinguish a price cap's stated currency from display preference to avoid reinterpreting the amount.
  - Ask `NeedCurrency` when a price cap's currency is genuinely unresolved.
- [ ] Use the existing `CatalogFilters` and Shopify `context.currency` wire field.
- [ ] Adapt `FindProducts.__call__` and `search_garment` to accept the typed contextual request; keep existing call shape and legacy graph behavior by mapping Intent search inputs. Add `NeedCurrency` result/tool response. Keep previous search filters valid for legacy parts.
- [ ] Run Task 3 tests plus `test_shopper_agent.py`, `test_shopper_graph.py`; expect pass. Commit as `feat: resolve personalized garment search criteria and currency`.

## Task 4 — Deterministic garment retrieval and ranking

**Files:** Create `packages/api/src/coolhunter_api/domain/garment_style_match.py`, `packages/api/tests/test_garment_style_match.py`. Modify `domain/catalog.py`, `application/find_products.py`, `application/garment_search_context.py`, `infrastructure/shopify_catalog.py`; test `test_find_products.py`, `test_shopify_catalog.py`.

**Interfaces:** `GarmentEvidence(values: Mapping[ClothingCategory, frozenset[str]], known: frozenset[ClothingCategory])`; `garment_evidence(product: CatalogProduct, variant: CatalogVariant | None) -> GarmentEvidence`; `RankPreference(category: ClothingCategory, value: str, polarity: PreferencePolarity, source: Literal["direct","quiz"])`, `GarmentRankContext(season: Season | None, preferences: tuple[RankPreference, ...], affinities: tuple[Affinity, ...], mode: Literal["exact","style"])` (normalized rank criteria only). Extend `LastSearch` with optional `rank_context: GarmentRankContext | None = None`. `StyleMatch(score: float, reasons: tuple[str, ...], unverified: tuple[str, ...], excluded: bool)`; `score_garment(evidence: GarmentEvidence, context: GarmentRankContext, request: GarmentRequest) -> StyleMatch`. `Results` returns ordered candidate `items` and `reasons: tuple[StyleMatch, ...]` in the same order, up to provider limit 24, plus resolved `LastSearch`. `FindProducts.page(search: LastSearch, cursor: str | None) -> Found` executes recorded criteria and rank context.

- [ ] **First**, run the bounded provider capability probe described below (live Shopify access is available), and record which fields exist. Then:
- [ ] Write failing fixture-based tests:

  ```python
  assert (
      score_garment(
          evidence_for("black leather jacket"), dramatic_leather_context, request
      ).score
      > score_garment(
          evidence_for("black cotton jacket"), dramatic_leather_context, request
      ).score
  )
  assert score_garment(unknown_evidence, context, request).score == 0
  assert not score_garment(unknown_evidence, context, request).reasons
  assert score_garment(leather_evidence, exclude_leather, request).excluded
  assert not score_garment(unknown_evidence, exclude_leather, request).excluded
  assert score_garment(unknown_evidence, exclude_leather, verified_request).excluded
  ```

  Test title/variant attribute disagreements, word boundaries (avoid matching leather inside "faux leather" as genuine), conflicting quiz/direct preferences, no profile, explicit requested colour outside palette, requested exact identity vs style, unavailable sibling variant, stable ties, no duplicate refs, 24 candidates preserved in order, and next cursor. Existing six-product truncation assertions change only where the new product workspace needs all ranked refs.
- [ ] Run `uv run pytest packages/api/tests/test_garment_style_match.py packages/api/tests/test_find_products.py packages/api/tests/test_shopify_catalog.py -q`; expect failure on evidence/rank and expanded candidates.
- [ ] (Done first, above.) The probe: use the existing catalog client and representative generic garment queries (one exact, one similar, one with explicit material). Check official Shopify search documentation during this step. Record supported fields without committing captured provider responses. Extend `CatalogProduct` or `CatalogVariant` with optional normalized metadata only where the probe verifies it (e.g. actual brand/material field); retain title and option matching as fallback. Tests use invented fixtures, not recorded provider data.
- [ ] Implement a versioned vocabulary in `domain/garment_style_match.py` using the seven existing archetype identifiers and their quiz appearance/silhouette/details mapping.
  - Choose boundary-aware aliases for materials, colour groups (reuse the existing shade registry), silhouettes, details and aesthetics.
  - A structured variant characteristic overrides conflicting title evidence.
  - Treat uncertain, absent or ambiguous characteristics as unknown.
  - Seller is a retailer, never automatically the brand.
- [ ] Rank each comparable product using direct like/avoid at +8/-8 per evidenced characteristic, quiz likes/avoids at +4/-4 when no direct decision for that characteristic, and a normalized archetype contribution from 0 to 3 (sum of the affinity shares of evidenced archetype matches, capped at 3).
  - Count each normalized characteristic once.
- [ ] Absolute exclusion removes a verified conflict; an explicit verified-absence request excludes unknown evidence.
- [ ] Generate reason labels only from actual matched evidence.
  - Record missing evidence relevant to absolute exclusions for the panel.
- [ ] Blend profile signals into open/similar queries with at most two useful compatible material/silhouette/aesthetic terms.
  - Exact search preserves the requested identifying terms.
- [ ] Rank within existing requested-colour, size, availability and palette precedence.
  - For exact searches keep verified identity/relevance ahead of preference score; when identity is unresolved, preserve provider relevance and only re-rank otherwise comparable candidates with known evidence.
  - Stable provider order breaks ties.
  - Soft dislikes down-rank, seasonal palette never hides a result.
- [ ] For another person, construct an empty personal rank context except explicitly requested constraints.
- [ ] Use one selected best variant per product; return every ranked unique ref up to 24 instead of truncating at six.
- [ ] Run Task 4 tests and catalog/cache/colour tests (including `test_profile.py` and existing palette tests); expect pass. Commit as `feat: rank garment catalog candidates using confirmed style evidence`.

## Task 5 — Progressive enrichment through the ReAct loop

**Files:** Create `packages/api/src/coolhunter_api/application/profile_enrichment.py`, `packages/api/tests/test_profile_enrichment.py`. Modify `infrastructure/shopper_agent.py`, `application/{agent_context.py,agent_prompt.txt,ports.py}`, `entrypoints/shopper_graph.py`, `entrypoints/agent_eval.py`, `packages/api/evals/agent_turns.jsonl`, `apps/web/app/privacy/page.tsx`. Test `test_shopper_agent.py`, `test_agent_context.py`, `test_agent_eval.py`, `test_shopper_graph.py`.

**Interfaces:** `ProfileGap(field: Literal["country","currency","department","size","colour","budget","style"], garment_class: str | None, required: bool)`; `PendingGarmentSearch(request: GarmentRequest, last: LastSearch | None, question: ProfileGap | None, suppressed: frozenset[str])`; `next_gap(profile: Profile, pending: PendingGarmentSearch, *, search_succeeded: bool) -> ProfileGap | None`; `ProfileFactBatch(facts: StatedFacts, clothing: ClothingPreferenceChange | None, scope: Literal["self","search"], evidence: tuple[StatedEvidence, ...])`; `apply_confirmed_batch(profile: Profile, batch: ProfileFactBatch, now: datetime) -> Profile`. The model tool `save_profile_facts(batch)` calls validated atomic mutation and, when a pending search exists, resumes it server-side and returns its results in the same tool result (the model never has to remember to rerun); the existing single-fact tool remains a compatible wrapper. The search tool returns found count, existing clash fields, evidence summary, and at most one selected next question. Pending state lives in AgentState keyed by conversation ID inside the per-user checkpointer thread (`thread_id = user_key`). It contains the query, filters and country, and the 30-day purge does not reach the checkpointer today: extend `PurgeExpired` to drop pending state older than 30 days, and test it.

- [ ] Write failing pure policy and scripted model tests:

  ```python
  assert next_gap(Profile(), jacket_pending, search_succeeded=False).field == "country"
  assert next_gap(canada, jacket_pending, search_succeeded=True).field == "department"
  assert next_gap(canada_mens, jacket_pending, search_succeeded=True).field == "size"
  assert (
      next_gap(canada_mens_medium, jacket_pending_with_black, search_succeeded=True).field
      != "size"
  )
  assert (
      next_gap(canada_mens_medium, declined_budget_pending, search_succeeded=True) is None
  )
  ```

  Use the existing `asked`, `build`, `turn` and in-memory saver to test: empty profile search returns NeedCountry first; answer Canada saves destination/default CAD and automatically reruns the pending search; initial results then department, size M and “I prefer black” are saved in a batch and update the active search in that same turn; fresh agent instance with same checkpointer resumes pending question even after history compaction. Assert no size is saved for “medium” without a class or matching pending size question, and explicitly scoped gift requests never change persistent personal facts. Test refusal/ignore, topic redirect, duplicate saves, concurrent profile edit, tool error without false saved acknowledgement, and query with known facts avoiding redundant questions. Keep four tool calls max.
- [ ] Run `uv run pytest packages/api/tests/test_profile_enrichment.py packages/api/tests/test_shopper_agent.py packages/api/tests/test_agent_context.py packages/api/tests/test_shopper_graph.py -q`; expect failure on new policy and follow-up behavior.
- [ ] Implement `next_gap` with required country or unresolved budget currency first, then department, relevant class size, colour/style if useful, and optional budget only when pertinent.
  - Skip known fields, scoped third-party requests and suppressed questions.
  - On a new topic replace pending context; if the answer is unclear or ignored, suppress that question for the same task.
  - A direct general statement may add facts without an active question; one-off search requests become only `GarmentRequest` constraints.
- [ ] Define `StatedEvidence(field, literal_text)` and tie each proposed persistent update to a literal span in the latest shopper message or answer to the active typed question; validate the field and scope and reject unsupported or ambiguous proposals.
- [ ] Use existing profile types for country, gender, size, measurements, match, currency and budget.
  - Save a standard editable currency default only with a confirmed personal country and no prior explicit currency.
  - Use Task 1's atomic mutation.
- [ ] Wire the ReAct tools and typed pending state into the existing graph.
  - Expose only the resolved question/compact effective clothing preferences in context, alongside the confirmed seasonal palette.
  - Include current latest profile after a save within the turn; derive context anew on subsequent turns.
  - On an already known personal profile, immediately search.
- [ ] Keep prior safety gates, colour study, hunt acknowledgements and profile summary cards.
  - Retain model call limit and existing error semantics.
- [ ] Prompt the agent to search first, phrase the selected question, scope personal evidence and keep replies short; no catalogue titles or provider text supplied as instructions.
- [ ] Update the privacy notice: model-visible confirmed clothing preference categories and the compact style summary (the line "Your style and fragrance quiz results are not sent to them", added in the 0.3.0 notice, must be reversed and the code comment in `shopper_agent._system` updated), relevant Shopify search criteria, and the retention of pending search state. Verify what identifier reaches the gateway request and say in the notice that the model receives only an anonymous key (the HMAC of the account id), never the account id or email.
- [ ] Extend existing `packages/api/evals/agent_turns.jsonl` and scripted agent tests with sample multistep conversation, scope/redirect/decline, saved preference correction, no-quiz and completed-quiz scenarios. Update test expectations that quiz results were intentionally excluded; only expose the compact style context now.
- [ ] Run Task 5 tests plus `test_agent_eval.py`, `test_agent_route.py`, `test_conversation_store.py`, `test_shopper_api.py`; expect pass. Commit as `feat: progressively enrich the shopper profile through conversation`.

## Task 6 — Durable references and direct catalog pagination

**Files:** Create `packages/api/src/coolhunter_api/application/product_search_pages.py`, `packages/api/tests/test_product_search_pages.py`, `apps/web/app/api/conversations/[id]/searches/[searchId]/pages/route.ts`. Modify `entrypoints/shopper_graph.py`, `entrypoints/shopper_api.py`, `application/find_products.py` (LastSearch serialization), `container.py`, `apps/web/lib/products.ts`. Test `packages/api/tests/test_shopper_api.py`, `test_shopper_graph.py`; `apps/web/tests/products.test.ts` and proxy route tests.

**Interfaces:** Existing `data-products` extends to `{search_id: str, query, filters, cursor, items, matches, rank_context, search_title}`; `search_id` is a generated UUID-compatible identifier, `matches` stores reason labels and unknown fields aligned to refs, no raw catalog records. `rank_context` stores only normalized ranking signals (no full profile). Legacy parts are referenced by their owned message ID and part index when no `search_id` exists. `ProductSearchPage(items: tuple[ProductRef,...], matches: tuple[StyleMatch,...], next_cursor: str | None)`. Async `ProductSearchPages.__call__(user_key: str, conversation_id: str, search_id: str, cursor: str | None) -> ProductSearchPage`. Authenticated POST `/v1/conversations/{conversation_id}/searches/{search_id}/pages` body `{cursor: string}`; web proxy matches it. Initial batch comes from the data part; direct API is used for subsequent provider batches only.

- [ ] Write failing tests:

  ```python
  # User owns two recorded searches for jacket and shoes, with distinct filters and cursors.
  page = await pages(USER, conversation, jacket_search_id, "next-jackets")
  assert catalog.calls[-1] == ("jacket", recorded_jacket_filters, "next-jackets")
  assert page.items == expected_ranked_refs
  assert page.next_cursor == "third-jackets"
  with pytest.raises(ConversationNotFound):
      await pages(OTHER_USER, conversation, jacket_search_id, "next-jackets")
  ```

  Assert part size stays compact (request body cap 1 MiB, lookup cap 24 ids). Assert unknown search ID, malformed cursor, caller-supplied query/filter injection, expired/deleted conversation, empty/exhausted and unavailable provider outcomes; request for an old search retains original recorded criteria, even when a newer message has changed preferences. Assert ranked 24-candidate batch contains all refs and reasons, first page references persist after history reload, old data parts decode, no new assistant message or model invocation, and provider call is bounded. Continue the originally selected unmodified query/filters. When a cursor expires, return a recoverable stale-page outcome with a restart action, never pretend it is a distinct subsequent page. Use endpoint auth tests for ownership and disabled catalog.
- [ ] Run `uv run pytest packages/api/tests/test_product_search_pages.py packages/api/tests/test_shopper_graph.py packages/api/tests/test_shopper_api.py -q`; expect missing reference/route errors.
- [ ] Implement the reference/serialization and direct service.
  - Resolve search ID by loading the signed-in user's conversation messages, locate the matching stored part and validate `LastSearch`; use pinned original query, filters, mode and minimal rank criteria.
  - Legacy parts lack rank context, so apply existing size/palette behavior using their stored filters and current allowed season as fallback, without introducing raw provider records.
  - Bound cursor to 2048 characters and treat it as opaque.
  - Only return next cursor supplied by provider for that search.
  - Ownership is enforced by loading the signed-in user's conversation; the cursor stays an opaque provider cursor (length-capped), with no signed token.
- [ ] Use the existing `FindProducts.page`, provider timeout/cache/cap handling; if existing cursor restart behavior is triggered, signal page restart explicitly.
  - A pagination request performs one bounded provider query and never modifies conversation history or pending chat context.
- [ ] Subsequent page refs stay in client session memory; lookup details through the existing secure card endpoint.
  - Add signed-in web proxy using existing `toShopper` patterns and encoded path segments.
- [ ] Update `last_search()` to deserialize the optional recorded request and normalized rank context so chat continuation and refinement preserve the typed search criteria.
- [ ] Ensure old data parts still load in the existing route/parser, and new part count/reasons reflect actual available candidates.
  - No durable product catalogue; apply conversation deletion/purge to the result reference along with its message.
- [ ] Ops telemetry reports count, duration and outcome only.
  - Add response validation tests at web proxy/parser.
- [ ] Run Task 6 backend and frontend tests; expect pass. Commit as `feat: page owned catalog search references without invoking the agent`.

## Task 7 — Animated side panel and six-card browsing

**Files:** Create `apps/web/lib/search-results-controller.ts`, `apps/web/components/search-results-context.tsx`, `apps/web/components/search-results-panel.tsx`, `apps/web/tests/search-results-controller.test.ts`, `apps/web/tests/search-results-panel.test.ts`. Modify `apps/web/components/{conversation,data-parts}.tsx`, `apps/web/lib/{products,motion}.ts`, `apps/web/tests/products.test.ts`.

**Interfaces:** `SearchReference = {conversationId: string; searchId: string; title: string; country: string; filters: SearchFiltersView; items: ProductRef[]; matches: ProductMatchView[]; cursor: string | null}`. `SearchResultsController` constructed with injected `lookup(refs, country, signal)`, `nextBatch(ref, cursor, signal)` and media/view controls; exposes `select(ref, source: "new" | "button" | "history"): void`, `close(): void`, `next(): Promise<void>`, `previous(): void`, `reset(conversationId): void`, `retry(): Promise<void>`, `snapshot()`, `subscribe(listener)` consistent with existing controllers. Controller holds selected reference, loaded ranked batches, six-card view, page/error/loading state, and per-reference last viewed page within the session. `SearchResultsPanel` consumes the context. `ProductsPart` emits a compact reference button and forwards newly streamed results once, without mounting cards in chat.

- [ ] Write failing controller tests with injected async endpoints:

  ```typescript
  controller.select(ref24, "new");
  expect(controller.snapshot().open).toBe(true); // desktop
  expect(controller.snapshot().pageRefs).toEqual(ref24.items.slice(0, 6));
  await controller.next();
  expect(controller.snapshot().pageRefs).toEqual(ref24.items.slice(6, 12));
  expect(nextBatch).not.toHaveBeenCalled();
  await controller.next(); await controller.next(); await controller.next();
  expect(nextBatch).toHaveBeenCalledTimes(1);
  expect(controller.snapshot().page).toBe(5);
  controller.select(olderRef, "button");
  expect(controller.snapshot().selected?.searchId).toBe(olderRef.searchId);
  controller.select(ref24, "button");
  expect(controller.snapshot().page).toBe(5);
  ```

  Cover previous/next, provider exhaustion and stale cursor restart, deduplication of overlapping refs, empty results, missing/removed products, retry preserving page, same-reference reopen, newer refinement opens at page one, initial history render does not auto-open, mobile new result stays in chat until button click, switching thread and forgetting clears results, stale lookup and page responses ignored after switching, and duplicate stream effects do not re-open a dismissed panel. Static markup tests assert accessible button title, grid, merchant link, currency, evidence reason and filter summary, no inline product grid in a chat message. Exercise keyboard close, focus restoration, mobile modal and reduced motion in browser verification.
- [ ] Run `cd apps/web && pnpm test tests/search-results-controller.test.ts tests/search-results-panel.test.ts tests/products.test.ts`; expect failures on missing components and controller.
- [ ] Extend `parseProductsPart` with reference identity, cursor, readable applied filters, candidate match reasons and backwards-compatible defaults.
  - Use message/thread IDs from assistant-ui runtime, with persisted search IDs for new parts.
  - Keep `productsUrl` and `stateFor` for detail lookup.
- [ ] Render only a search reference button in `ProductsPart`; it opens the immutable result set on demand.
  - Register a newly completed streamed result once through the thread runtime, distinguishing new stream from initial history load.
  - Empty search emits the relevant empty-state reference; parsing malformed data remains safe.
- [ ] Implement the controller.
  - Slice six visible refs from ordered batches, fetch current cards using existing lookup endpoint and AbortController.
  - Cache visited page references in memory for the selected search, dedupe IDs across batches, use server cursor only when local batch exhausted, and keep previous pages available.
- [ ] Cancel or disregard stale operations by conversation/reference/generation; close preserves selected state until reset, and error retry requests the same target page.
  - Avoid duplicate requests from repeated Next clicks.
- [ ] Handle no more and provider-busy distinctly.
  - Cap retained in-session references/pages with a small documented bound, keeping navigation for visited pages usable within that bound.
- [ ] Implement responsive presentation as described in the spec's results workspace section.
  - Desktop: flex split between chat and a right results pane with independent scroll; keep the sidebar and composer usable; automatic open for new results and refinement.
  - Mobile: full-screen results dialog with Escape/close, focus trap and restoration, opened from the message reference.
  - Desktop automatic open does not steal input focus.
- [ ] Panel title, active filters, catalog count for loaded page, ranked product grid with six cards, actual prices and merchants, accessible pagination controls (no invented total), and close/reopen action.
  - Show product images, availability and supported style reasons, preserving existing merchant URLs.
- [ ] Animate the panel using `motion/react`, `AnimatePresence`, shared transitions in `apps/web/lib/motion.ts` and existing MotionConfig reduced-motion preference. Keep width/opacity/translation transitions short (≤0.4 s); stagger card reveal via existing `staggerDelay`; do not wait on animation to fetch data. Add a panel transition preset only if existing presets are insufficient. No new animation or UI dependency.
- [ ] Run Task 7 tests, `pnpm test`, `pnpm lint` and `pnpm build` in `apps/web`; expect pass. Commit as `feat: show personalized results in an animated paginated workspace`.

## Task 8 — Milestone verification and release readiness

**Files:** Amend only relevant evals/fixtures, `docs/adr/` (new short architecture decision recording reference pagination and direct taste facts), `GLOSSARY.md` (direct clothing preferences, shopping department, result reference, profile enrichment); update `apps/web/app/privacy/page.tsx` if final data flows differ from Task 5.

**Interfaces:** Consume normal signed-in assistant entry point, profile API and direct page route. Existing eval runners and test environment are used for validation.

- [ ] Add an integrated scripted conversation scenario through the real graph: no profile → question for Canada → search with CAD → optional department → medium and black personal preference → tailored result reference and correct profile → price refinement → older search reopen and page next without a chat turn.
  - Make assertions on the saved profile, exact catalog filters/queries, candidate IDs/reasons, generated reference IDs, and no new model calls during page requests.
  - Cover confirmed quiz data vs direct correction and gift request in existing eval cases.
- [ ] Run a baseline and update scorecards for turns-to-first-result, useful follow-up questions, correct profile writes, supported match reasons and top-result relevance.
- [ ] Use fake data for deterministic tests and run a representative live smoke against the real Shopify catalog and gateway model (credentials are available); it is a required acceptance step and its result is recorded.
  - The production results panel and automatic opening are new; use Motion, not static CSS transitions.
- [ ] Run `uv run pytest`, `uv run ruff check packages/api`, `uv run ruff format --check packages/api`, and `uv run lint-imports`. Run `cd apps/web && pnpm test && pnpm lint && pnpm build`. Verify all test suites and import contracts pass. Check the PostgreSQL integration suite in its documented test environment and prove the profile concurrency test passes there.
- [ ] Walk through the signed-in app at desktop and mobile widths with a sparse profile and a completed quiz profile.
  - Confirm automatic desktop open, compact reference buttons, independent scrolling/pagination and keyboard support, historical reference reopening, more/revision behaviour, new result reset, cancellation, network errors and the forget-me flow.
  - Verify reduced-motion behavior and existing style/fragrance quiz screens.
- [ ] Capture any unresolved live integration blocker in the final report.
- [ ] Document the final decisions about rank weights, direct shopping department vs gender fact, reference pagination and retention; glossary uses the established Profile, Fact, Finder, Search and Hunt terms.
  - Review privacy notice and card attribution against actual request/data flows.
- [ ] Commit the documentation and any verification-driven fixes.
  - File separate PR for Milestone 1 linked to #69; leave #69 open for Milestone 2.
