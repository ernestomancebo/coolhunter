# Fragrance tools in the conversation Implementation Plan (PR 2 of the perfume work)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The shopper can recommend, search, find similar and alternative, inspect and compare fragrances through the 10ML MCP; with no quiz and no scent data it asks up to two questions, searches with the answers and saves the scents the person states to "Scents you like" in My Fragrance.

**Architecture:** A new profile fact `scents` (liked and avoided notes the person stated), kept apart from the quiz fact and rollback-safe as a new top-level key. A deterministic discovery ranking without projection. An application service `FragranceAdvisor` that calls the `FragranceDiscovery` port from PR 1, applies the exclusions and the ranking, and returns compact results. Three model tools behind a flag that stays off until the results panel (PR 3) ships.

**Tech Stack:** Python 3.14 FastAPI, LangGraph shopper, pydantic, Next.js 16 for My Fragrance.

**Spec:** `docs/superpowers/specs/2026-12-20-personalized-search-design.md` (Milestone 2), ADR 0019, ADR 0018, ADR 0020's evidence rules, and `docs/superpowers/plans/2026-12-21-fragrance-mcp-probe.md` (binding for provider behaviour). Stacked on PR #87 (`feat/fragrance-mcp-probe`).

## Global Constraints

- Provider: the PR 1 port `FragranceDiscovery` (`application/ports.py`) and `TenMLDiscovery`. The quiz keeps `FragranceCatalog` (REST) and its `rank_fragrances` unchanged: do not edit `tenml_catalog.py`, `application/fragrance_discovery.py` or `domain/fragrance_ranking.py`.
- Two classes are named `FragranceDiscovery` (the MCP port in `ports.py`, and the quiz service in `application/fragrance_discovery.py`). Use import aliases; name the new service `FragranceAdvisor`.
- Projection is shown, never scored. The quiz preview keeps its 5% weight.
- Only terms, note tags, enums and provider ids reach 10ML: never a user key, profile or account identifier. Favourites sent as `likes` must be provider ids, resolved with `get()` first (a bare name is silently resolved to one concentration).
- Limits (checked before sending, never truncate avoided notes): liked and avoided notes at most 8 each, 60 characters each.
- Avoided notes are filtered locally as well: any candidate whose notes, pyramid or accords include an avoided note is dropped, and a candidate with no scent evidence is dropped when avoided notes are set. A fragrance-free quiz answer suppresses discovery (the shopper says so and offers nothing).
- A named lookup or comparison is always allowed, and may explain a conflict with the saved taste. Favourites are excluded from discovery but allowed in lookup, compare and similar.
- Concentration identity (PR 1): a bare name is `assumed_concentration`, a missing version is `other_version`, never the answer. Never substitute a flanker.
- The model never sees quiz answers, scores or mood. It sees a compact `fragrance` summary: liked notes, avoided notes, occasions, and whether the person is fragrance-free. No account identifier, ever.
- A chat save needs a literal span of the latest user message that states the note (the ADR 0020 evidence rule), is never made for someone else, and is saved at once.
- The quiz supersedes the stated scents; the two never compete. Saving the quiz deletes `scents` in the same `mutate`. While a quiz fact exists, `save_scents` is refused (the scents mentioned shape only that one search, and the shopper says so and points to My Fragrance); ranking reads the quiz when there is one and the stated scents otherwise, never both. Clearing the quiz does not bring old scents back.
- A stated note is stored as the person said it (normalised) and is what goes to 10ML. Its scent class, one of the quiz's 11 class ids or none, is found in this order: exact lookup of the normalised note in the quiz class term lists (`_SCENTS[...][3]`); else the model's proposal from the closed list of 11, accepted only when the quote supports the note and marked `guessed`; else none. A note with no class still goes to 10ML and still counts as an avoid; it adds nothing to family percentages. A named perfume is not a note: it is resolved with `get()` and used as a `like` for that search only, never saved to `scents`. A mood or occasion goes to the occasion filter, not to `scents`.
- At most 2 fragrance questions per task; a declined question is not asked again for that request. The per-turn tool cap stays 4; a turn makes at most 3 provider calls.
- The tools sit behind `Settings.fragrance_tools_enabled` (default false, env `COOLHUNTER_FRAGRANCE_TOOLS_ENABLED`) until PR 3 ships.
- Rollback: `Profile` ignores unknown top-level keys on read, so `scents` must be a new top-level key; no nested field is added to `FragranceFact`.
- Commit messages plain and conventional, no attribution trailer. Never `git stash`. Never read `.env`. Live evals only through the Doppler wrapper, run by the controller.

## Review Focus

- A scent the person says about someone else ("my sister loves oud") is never saved, and a gift search ignores the saved taste.
- A note both liked and avoided across two turns: the latest statement wins and nothing contradictory is stored.
- The quiz and the stated scents: saving the quiz deletes the stated scents in the same write, so no moment holds both; a chat scent after a quiz is refused and used for that search only; "Clear my fragrance" clears both; forget-me clears both; clearing the quiz does not revive deleted scents.
- A scent the table does not know and the model mislabels: the class must be one of the 11 ids or none, a guess is marked, and a note with no class still searches and still excludes.
- No-quiz, no-data, no-note request: exactly the cold-start path, at most 2 questions, then a search with what was answered (or the request alone).
- Fragrance-free quiz result: discovery is suppressed but a named lookup works.
- A name the index does not cover (e.g. Chanel) is reported as not in the index, never as an outage and never replaced by a lookalike.
- Avoided notes: a provider pick that carries one is dropped locally even if the provider returned it.
- The per-turn budget: favourites resolution plus a search plus a save must fit under the call caps.

## File Structure

- Modify `domain/profile.py`: `ScentsFact`, `Profile.scents`, fact-kind registration.
- Create `domain/fragrance_taste.py`: `FragranceTaste`, `rank_discovery`.
- Create `application/fragrance_advisor.py`: `FragranceAdvisor`.
- Modify `application/profile_settings.py`, `entrypoints/profile_api.py`, `application/fragrance_quiz.py` (clear), `entrypoints/shopper_graph.py` (forget wiring): read view, edits, clear.
- Modify `infrastructure/shopper_agent.py`, `application/agent_context.py`, `application/agent_prompt.txt`, `application/profile_enrichment.py` or a new `application/scent_evidence.py`, `platform/settings.py`, `infrastructure/container.py`: tools, context, flag.
- Modify `apps/web/components/profile/profile-page.tsx`, `fragrance-row-actions.tsx`, `apps/web/lib/profile.ts`, `profile-summary.ts`, a new `apps/web/lib/scents.ts`: My Fragrance.
- Modify `apps/web/app/privacy/page.tsx`, ADR 0019, `docs/agent.md`, `GLOSSARY.md`.
- Modify `entrypoints/agent_eval.py`, `evals/agent_turns.jsonl`: stubs and rows.
- Tests beside each.

## Task 1: The `scents` fact

**Files:** `domain/profile.py`, `application/profile_settings.py`, `entrypoints/profile_api.py`, `application/fragrance_quiz.py`, `entrypoints/shopper_graph.py`, tests.

**Interfaces:** Produces, in `domain/profile.py` (frozen, `extra="forbid"`):
- `ScentNote(note: str, scent_class: str | None = None, guessed: bool = False)`: note 1 to 60 characters normalised to lower case with collapsed spaces and accents folded; `scent_class` one of the quiz's 11 class ids or None; `guessed` only true when a class is set.
- `ScentsFact(liked: tuple[ScentNote, ...] = (), avoided: tuple[ScentNote, ...] = (), confirmed_at: AwareDatetime)`, each list at most 8, no duplicate notes, and no note in both lists (the validator raises).
- `scent_class_for(note: str) -> str | None` in `domain/fragrance_quiz.py`: exact lookup of the normalised note in the quiz class term lists; None when absent.
- `Profile.scents: ScentsFact | None = None`; `"scents"` added to `FactKind` and `FACT_KINDS`; `STALENESS["scents"] = None`; counted by `is_empty`.
- `Profile.with_scents(liked_add=(), avoided_add=(), remove=(), now) -> Profile` (raises `ValueError` when `fragrance` is set; the caller refuses first): adds, with the latest statement winning (a note added to one list leaves the other), caps at 8 per list by dropping the oldest, returns the profile unchanged when nothing changes.
- API: `GET /v1/profile` carries `scents` (null or `{liked, avoided, confirmed_at}`); `PUT /v1/profile/scents` replaces both lists (validated as above, 422 on a violation); `DELETE /v1/profile/scents` (204). The existing `DELETE /v1/profile/fragrance-quiz` is unchanged.
- Saving the quiz (`FragranceQuiz.confirm`) sets `fragrance` and clears `scents` in the same `mutate`. "Forget my fragrance" in chat and the My Fragrance "Clear my fragrance" action clear the quiz fact and `scents` together (one `mutate`); forget-me clears `scents` too.

- [ ] **Step 1: Failing tests:** validator cases (duplicates, overlap, caps, length, normalisation, class and guessed rules); `scent_class_for` (bergamot is citrus, jasmine is floral, oud is woods, ambroxan is None); quiz confirm deletes stored scents in one write and a failed write leaves both untouched; `with_scents` raises when a quiz fact exists; `with_scents` (latest wins, cap drops the oldest, no-op returns the same object); a stored profile holding `scents` loads, and one without it still loads; `is_empty` with only scents; forget-me and `forget("scents")`; the three routes including 422; both clears.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** as above, following the quiz fact's registration pattern (`FactKind`, `FACT_KINDS`, `STALENESS`, `Fact` union, `_FIELD`, `forget`).
- [ ] **Step 4: Covering tests, ruff, `lint-imports`; expect PASS.**
- [ ] **Step 5: Commit** `feat: keep the scents a shopper states in their profile`.

## Task 2: My Fragrance shows and edits the scents

**Files:** `apps/web/lib/scents.ts`, `apps/web/lib/profile.ts`, `profile-page.tsx`, `fragrance-row-actions.tsx`, proxies under `apps/web/app/api/profile/`, tests.

**Interfaces:** Consumes Task 1's API. Produces `parseScents`, `scentsApi.replace(liked, avoided)` and `scentsApi.clear()`, proxies for `PUT` and `DELETE /api/profile/scents`.

- [ ] **Step 1: Failing tests:** `parseScents` (null, valid with and without a class, malformed); the My Fragrance row lists stated liked scents under "Scents you like" and stated avoided under "Scents you avoid" (the quiz's own tags replace them once a quiz exists, since the fact is deleted), a guessed class shown only as the note (no class label), each tag with a remove button (at least 24 px target, accessible name "Remove <note>"); the row is no longer empty when only scents exist and its summary then reads "Still exploring"; "Clear my fragrance" calls both clears; the empty row text mentions the chat ("Tell the shopper which scents you like, or take the quiz").
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Removing a tag calls `scentsApi.replace` with the remaining notes. Adding is by chat only (no input field) in this PR. Show the preferred projection as a plain word (Close to skin, Moderate, Prominent) from the quiz answers when present, in the same row.
- [ ] **Step 4: `pnpm lint`, the web tests and `pnpm build` in `apps/web`; expect PASS.**
- [ ] **Step 5: Commit** `feat: show and edit stated scents in My Fragrance`.

## Task 3: Discovery ranking and the advisor service

**Files:** `domain/fragrance_taste.py`, `application/fragrance_advisor.py`, `domain/fragrance_quiz.py` (a public note-terms helper only), tests.

**Interfaces:**
- `FragranceTaste(liked_notes: tuple[str, ...], avoided_notes: tuple[str, ...], favourites: tuple[FragranceProfile, ...], moods: tuple[str, ...], occasions: tuple[str, ...], fragrance_free: bool)`, built by `FragranceTaste.from_profile(profile, favourites) -> FragranceTaste`: from the quiz when `profile.fragrance` exists (through a new public `quiz_note_terms(answers) -> tuple[str, ...]` in `domain/fragrance_quiz.py`, using the existing note vocabulary, plus its avoids, occasions and moods), otherwise from `profile.scents`; never both; empty when the profile has neither. A request's own notes are added on top for that search only.
- `rank_discovery(taste, candidates, *, limit=6) -> tuple[FragranceMatch, ...]`: the same weights as `rank_fragrances` for favourite tags (40), notes (30), mood and impression (15) and occasion (10), no projection, normalised over the signals that exist; drops candidates with an avoided note, candidates without scent evidence when avoided notes exist, and the taste's own favourites; returns `()` when `fragrance_free`; stable order `(-score, house, name, concentration, id)`; the reasons are human sentences built only from verified evidence ("has vanilla and amber, which you like").
- `FragranceAdvisor(discovery: FragranceDiscoveryPort, clock)` with `async advise(request: FragranceRequest, profile: Profile) -> FragranceAnswer`, where `FragranceRequest(mode: Literal["recommend","search","similar","alternatives"], description: str | None, liked_notes: tuple[str, ...], avoided_notes: tuple[str, ...], occasion, season, audience, like: FragranceRef | None, steer, scope: Literal["self","other"] = "self")` and `FragranceAnswer(status: Literal["results","fragrance_free","not_in_index","other_version","unavailable","needs_question"], items: tuple[RankedFragrance, ...], taste_used: tuple[str, ...], generic: bool, relaxed: bool, question: Literal["scents","occasion"] | None)`. `RankedFragrance(profile: FragranceProfile, reasons: tuple[str, ...], projection_label: str | None)`.
- A second method `async inspect(refs: Sequence[FragranceRef], compare: bool, profile) -> FragranceInspection` for `get` and `compare` (resolving each ref to a provider id first, never comparing a substituted concentration).
- Provider calls per turn at most 3 (favourite resolution counts); favourites beyond what fits are dropped from `likes`, and `taste_used` says so. Scope "other" uses no profile taste.

- [ ] **Step 1: Failing tests** for `rank_discovery` (weights, normalisation without projection, the exclusions, fragrance-free, stable order, reasons only from evidence, a candidate with an avoided note dropped even when the provider ranked it first) and for the advisor with a fake port (recommend with merged taste and ids for favourites; search; similar and alternatives keep the provider's order for the comparable candidates; not-in-index, other-version and unavailable mapped to statuses; generic picks flagged; the call budget; scope "other"; the no-data path returns `needs_question` with the right question and a request that already carries notes does not).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Existing `test_fragrance_ranking.py` must pass unchanged.
- [ ] **Step 4: Covering tests, ruff, `lint-imports`; expect PASS.**
- [ ] **Step 5: Commit** `feat: rank fragrance discovery without projection and add the advisor`.

## Task 4: The tools, the model's view, and the flag

**Files:** `infrastructure/shopper_agent.py`, `application/agent_context.py`, `application/agent_prompt.txt`, `platform/settings.py`, `infrastructure/container.py`, `testing.py`, `apps/web/app/privacy/page.tsx`, ADR 0019, `docs/agent.md`, `GLOSSARY.md`, tests.

**Interfaces:** Consumes the advisor. Produces `Settings.fragrance_tools_enabled: bool = False`; two tools registered only when it is true and the agent is enabled: `find_fragrances(mode, description, liked_notes, avoided_notes, occasion, season, audience, like_name, like_house, steer, for_someone_else)` and `inspect_fragrances(names, houses, compare)`; `fragrance_context(profile) -> dict` in `agent_context.py`; a `fragrance` entry in the model-visible memory.

- [ ] **Step 1: Failing tests:** each tool's description is in `TOOL_DESCRIPTIONS`; the tools are absent with the flag off; the model-visible memory carries `{liked, avoided, occasions, fragrance_free}` and nothing else of the quiz (no answers, scores, moods, affinities, favourites' ids); a find result returns to the model only compact lines (name, house, concentration, family, up to five notes, projection word, our reasons), the taste used and the status, never links or provider text; not-in-index, other-version and unavailable statuses reach the model as distinct reasons; the tool-call cap still holds (a cold-start turn with a search and a save fits under 4).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Extend `ShopperTools.__init__` with the advisor; the prompt gains a short fragrance paragraph: when to use each tool, say what 10ML does not cover, never invent notes or projection, explain only from the reasons given, mention a conflict with the saved taste only on a named lookup. Update the comment at `shopper_agent.py:746-750` and the `agent_context.py` docstring. The privacy page: the model providers now also see the scents the person stated and the notes, occasions and fragrance-free status from the quiz summary, still never quiz answers or scores; the 10ML processor line says chat-derived search terms and ids are sent. ADR 0019 addendum and `docs/agent.md` describe the tools and the flag; `GLOSSARY.md` gains "Stated scent".
- [ ] **Step 4: Covering tests, ruff, `lint-imports`, the full API suite on a throwaway Postgres; expect PASS.**
- [ ] **Step 5: Commit** `feat: add fragrance tools to the shopper behind a flag`.

## Task 5: Cold start, saving scents, evals

**Files:** `application/scent_evidence.py`, `infrastructure/shopper_agent.py`, `application/profile_enrichment.py` (only if the pending state needs it), `entrypoints/agent_eval.py`, `evals/agent_turns.jsonl`, tests.

**Interfaces:**
- `save_scents(liked: list[ScentInput], avoided: list[ScentInput], evidence: str, for_someone_else: bool = False)` with `ScentInput(note: str, scent_class: Literal[<the 11 class ids>] | None)`, as a model tool: refused with reason `quiz_on_file` when `profile.fragrance` exists (the result tells the model to use the notes for this search only and to point the person to My Fragrance); refused when for someone else or when `names_someone_else(ctx.text)`; the stored class is `scent_class_for(note)` when the table knows the note (the model's value is ignored), else the model's value marked `guessed`, else None; each note must appear (casefolded) in a span of the latest user message of at most 200 characters (reuse the ADR 0020 span rules); never accepts a forget; one `profiles.mutate` with `Profile.with_scents`; the result tells the model what was saved, and an unsupported note comes back as `unsupported` with the reason and a hint to resend the person's words.
- Cold start: `find_fragrances` with no quiz, no stated scents and no notes in the request returns `status: needs_question` with `question` `"scents"` first, then `"occasion"`; the count of questions asked for this task lives in the agent checkpoint beside the garment pending state (a new key that the 30-day expiry and `_fresh` handling tolerate, and that a garment turn does not read), a third call searches with whatever was answered, and a declined question is not asked again for the same request.
- Evals: a `fragrance` group in the closed `group` literal; stubs for the three tools in `stub_tools` and `TOOLS`; `row_profile` understands `scents`; checks `saves` and `profile_has` work for scents. Rows: cold start asks scents first; second question then search; saves "I love vanilla and hate patchouli" with the quote; classes an unknown note ("ambroxan") as a guess; refuses a save when a quiz is on file and still searches with the notes; refuses a gift scent ("my sister loves oud"); no save claim without a save; named lookup of an uncovered house says not in the index; fragrance-free person gets no discovery; stated avoid is respected; two questions at most.

- [ ] **Step 1: Failing tests** (unit): evidence gate cases (quote absent, a note not in the span, someone else, over 8, overlap with the avoided list, normalisation, quiz on file, an invalid class id, a model class overridden by the table), the cold-start counter and its expiry, the graph still tolerates a checkpoint with only the old pending shape, and the eval stubs mirror the real tool descriptions (`test_agent_eval.py` pattern).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Add the eval rows; the unit suite never calls the network. The controller runs the live evals separately.
- [ ] **Step 4: Covering tests, ruff, `lint-imports`, the full API suite on a throwaway Postgres; expect PASS.**
- [ ] **Step 5: Commit** `feat: ask up to two scent questions and save the scents a shopper states`.
