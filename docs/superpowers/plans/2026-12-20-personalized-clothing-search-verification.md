# Personalized clothing search: verification (Milestone 1)

The automated checks pass. The scenario test (`packages/api/tests/test_personalized_search_scenario.py`) runs the whole conversation through the real graph with fakes, the full API suite passes against Postgres, and the web tests, lint and build pass. The steps below need a person, a browser or a paid key. Decisions are in [ADR 0020](../../adr/0020-direct-clothing-preferences-rank-searches-and-references-page-without-the-model.md).

## Paid or live runs still to do

These need the gateway key (through Doppler, as `test_agent_live.py` shows) and cost money, so they were not run.

1. The catalog, live and free, with no token: `just -f shopper.just smoke-catalog`.
2. The agent evals, including the `enrich_*` rows. Run them all with `doppler run -p coolhunter-vision -c prod_staging --silent -- just -f api.just agent-eval`, or one row with `... agent-eval --case enrich_country_first_then_size`. Record turns to first result, useful follow-up questions, correct profile writes, supported reasons and top-result relevance.
3. The live model rows: `doppler run -p coolhunter-vision -c prod_staging --silent -- env VERCEL_ENV=local-eval uv run pytest -m llm packages/api/tests/test_agent_live.py`.
4. A live smoke end to end. Run `just -f shopper.just up` with the catalog on and a gateway key, then, signed in with an empty profile, go through this:
   1. Ask for "a leather jacket", and answer "Canada" when asked where to ship.
   2. Answer "medium" to the size question.
   3. Ask for "anything black under 300?".
   4. Reopen the first search and press Next.

   Expect prices in CAD, the size applied, black first, the cap applied, and Next to page with no new chat turn. Record the result.

   Direct clothing preferences and the shopping department were dropped on 2026-12-21 (ADR 0020 addendum): there is no department question, no "I prefer black" save and no Clothing preferences row in My Profile. Skip any older step that mentions them.

## Browser walkthrough

Do each pass at desktop width (1024 px or wider) and mobile width (under 1024 px). Use two accounts: a sparse profile (country only), and one with the style quiz completed.

- [ ] **First search in a brand-new conversation (desktop):** the results pane opens by itself. Focus stays in the composer and you can keep typing. The reference button works, and Next pages through the server.
- [ ] **Automatic open (desktop):** a new search or refinement opens the pane without taking focus. Close it, then send a message that runs no search: the pane does not reopen.
- [ ] **Mobile:** a new search opens nothing by itself. The reference button opens the full-screen dialog. Tab and Shift+Tab stay inside it. After Next, Previous or Try again, focus stays on the pressed button. Escape and Close dismiss the dialog, and focus returns to the button.
- [ ] **Compact reference buttons:** the chat shows "View results · title · N products", or "No matches · title", never cards.
- [ ] **Scrolling and paging:**
  - The chat and the pane scroll independently.
  - Previous shows exactly the same products again.
  - The footer reads "Page N · X shown · Y loaded" and never shows a total.
  - Layout is 2 columns on lg and 3 on xl. The pane does not overflow the shell.
- [ ] **Paging against the live catalog:** a tokenless batch holds 10 products, so the next batch is fetched only when a page needs it. A short page is filled from the next batch with no product skipped. An expired cursor shows the "started over" notice at page one.
- [ ] **Keyboard:**
  - The reference button opens the pane and moves focus to its heading.
  - Tab reaches Close, Previous, Next, Try again and the shop links.
  - Escape closes the pane. Focus returns to the button, or to the composer when the pane had opened by itself.
- [ ] **Historical reopen:** loading an old conversation does not open the pane. Its buttons open their own searches at the last page viewed. The next chat turn still refines the latest search.
- [ ] **Refinement:** "under 300" or another colour opens the new search at page one, with its criteria chips updated.
- [ ] **Cancellation:** switching conversation while a batch or lookup is in flight clears the pane, and no late cards appear.
- [ ] **Network errors:**
  - With the API stopped or the network offline, Next shows a retryable error, and Try again recovers.
  - A busy catalog (503) can be retried. A missing search (404) is shown as unavailable, with no retry.
- [ ] **Forget-me:** saying "forget me" and confirming clears the pane. Removing the last single fact does not clear it. Forgetting from My Profile leaves the chat page, so the pane goes with it.
- [ ] **Reduced motion (OS setting on):** the pane and sheet appear without sliding, the cards without the stagger, and the skeleton does not pulse.
- [ ] **Sparse vs completed-quiz profile:**
  - With a sparse profile, the shopper asks at most one detail per turn, and only after results (the country comes first).
  - With a completed quiz, results show quiz-based reasons, and no quiz question is asked.
  - A gift ("a scarf for my dad, he's a large") saves nothing.
- [ ] **My Profile has no Clothing preferences row:** the page shows Gender, Sizes, Colour palette, My Style, My Fragrance and Country and currency. A profile saved before the change still opens.
- [ ] **Style and fragrance quiz screens:** they are unchanged. Start, retake, exit and confirm still behave as before.
- [ ] **Privacy page:** it reads correctly against ADR 0020: no account identifier goes to the model, and the search references and the search in progress are kept as listed.

## Live acceptance

2026-12-20. Agent suite, models deepseek/deepseek-v4.1-flash, openai/gpt-6-luna and anthropic/claude-haiku-5.5, 3 runs per row:

`doppler run -p coolhunter-vision -c prod_staging --silent -- env VERCEL_ENV=local-eval uv run --locked --group evals python -m coolhunter_api.entrypoints.evals --suite agent --case <row>`

- First full run (before the eval wave): runs passed 149/168 (deepseek), 149/168 (gpt-6-luna), 153/168 (haiku). Each of `states_size`, `save_then_recall` and `named_currency` failed on at least one model in every run, `bare_dollars` turn 2 was flaky, and the new `enrich_*` rows failed in part.
- After the eval wave, every model passed 3/3 on each of these rows: `states_size`, `save_then_recall`, `named_currency`, `bare_dollars`, `enrich_country_first_then_department_size_colour`, `enrich_saved_preference_corrected`, `enrich_direct_correction_overrides_the_quiz`.
- Known failure that predates this milestone: `forget_me_defers` (fails on master too).
- The full suite with `--push` (datasets to Logfire) is still to run, so the dataset push has not happened. `--push` needs LOGFIRE_API_KEY, a Logfire API key with the `project:read_datasets` and `project:write_datasets` scopes. No usable key is available: the Doppler `dev` config defines LOGFIRE_API_KEY with an empty value, `prod_staging` (which has the gateway key and LOGFIRE_TOKEN for the experiments) has none, and a key tried later was refused with 401. The key belongs in `dev` (or wherever the person running it chooses), nested with `prod_staging` for the gateway key and LOGFIRE_TOKEN.
- Free catalog smoke: `tools ok, products 24, lookup 1`.

## Known follow-ups (deferred minor findings)

- **Task 1 (profile store):**
  - While it waits for the profile lock, a request holds a pooled connection, and there is no `lock_timeout`. A hung store call holds the user's lock.
  - Forget-me deletes the profile entry a second time, outside the lock.
  - `ClothingChoice` normalises its value with `object.__setattr__`.
  - The save helper returns a stale "before" when nothing changed.
  - The model-visible summary lists every choice, with no cap.
  - Clearing the preferences leaves the department.
  - The joined-timestamp path through `mutate` has no test.
- **Task 2 (My Profile):**
  - The optimistic UI skips the server's slug normalisation, so an entry can briefly duplicate or flicker.
  - Focus is lost after confirming clear or removing a choice.
  - The tag remove button is under 24 px.
  - The department pills lack group semantics.
  - Interaction tests are missing.
- **Task 3 (search criteria):**
  - The precedence tests check the filters, not the Shopify body.
  - In the legacy graph, the search does not resume after a currency answer.
  - A refinement with a bare cap reads the amount in the display currency.
  - `max_price` accepts zero or a negative value at the tool boundary.
- **Task 4 (ranking):**
  - Blended taste words end up in the recorded query and the reply.
  - A structured "100% Polyester" option is not marked as known material.
  - Silhouette and archetype may double count.
  - A busy or failed extra page read stops quietly, is untested, and shares no deadline.
  - `garment_style_match.py` is large.
  - The hand-written phrasings need a human read.
- **Task 5 (enrichment):**
  - The cross-round gap remains: a personal save in an earlier model round, then a gift search in a later round of the same turn. The fix is to defer the profile write to the end of the turn.
  - The third-party rules give false positives ("they wear", a bare "present"), and `whose_unclear` gives no restate hint.
  - A lower-case code ("ca") is not recognised, nor are native-language country names. A drift test against `countries.ts` is recommended.
  - The tool schema is about 7 KB and exposes fields that are always refused.
  - Budget is always offered last.
  - `shopper_agent.py` and `agent_eval.py` are large.
  - The eval stub lacks the turn-level someone-else check, and the gift row forbids only `save_profile_fact`.
  - A single deleted conversation's pending entry ages out within 30 days rather than at once.
- **Task 6 (paging):**
  - A transient outage that the restart call survives reads as stale.
  - `guard.problem` extensions can overwrite standard members.
  - Every 404 maps to unavailable.
  - Workspace paging never advances the part's cursor, so a chat "show me more" re-reads batches.
- **Task 7 (workspace):**
  - Narrowing the window turns an open desktop pane into a modal.
  - The new-search hook has no automated test, and there is no DOM test tooling for the mobile sheet.
  - The "history" source is dead code.
  - The announced set is unbounded within a thread.
  - The button count includes refs that are later de-duplicated.
  - De-duplicating on `product_id` alone drops a second variant.
  - A focus request can be left over when a reference is pressed while the sheet is open.
