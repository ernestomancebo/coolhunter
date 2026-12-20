# Personal Style Quiz Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A full-screen, game-like style quiz at `/profile/style-quiz` that scores seven archetypes on the server, saves a confirmed `personal_style` fact on the profile, and shows it as a "My Style" row on My Profile.

**Architecture:** The quiz definition and scoring are pure domain code in the API (`domain/style_quiz.py`). The confirmed result is a new optional fact on the `Profile` JSONB, so it rides the existing store, forget-me and `is_empty` paths. A small application service backs four routes under `/v1/profile/style-quiz`, which the web app proxies. The web quiz is a React-free controller (as onboarding and My Profile are) driving a Motion screen. Photos sit behind an image manifest and ship as placeholders.

**Tech Stack:** Python 3.14, FastAPI, pydantic, pytest, import-linter; Next.js 16, React 19, Motion (`motion/react`), vitest, Biome, pnpm.

**Spec:** `docs/superpowers/specs/2026-12-18-personal-style-quiz-design.md`

**Out of scope (a later plan):** the "Recommendation behavior" section of the spec: Stylist context, Finder ranking, similar-style search. This plan only stores the fact those will read.

**Workspace:** a new worktree off master: `git worktree add .worktrees/style-quiz -b feat/style-quiz master`, then `uv sync --locked` and `pnpm --dir apps/web install --frozen-lockfile`. This plan file is untracked in the old worktree; copy it into the new one and commit it with Task 1. Never use `git stash`.

## Global Constraints

- Eight questions. Questions 1–4 (appearance, outfits, silhouettes, details) are required, one to three selections each. Questions 5–8 (colours, materials, aesthetics, things to avoid) take zero to three.
- Seven archetypes, in this order: Sporty, Classic, Elegant, Romantic, Creative, Dramatic, Magnetic.
- Each required question contributes 25% of the score, divided equally between its selected archetypes. Show all seven scores; ties stay equal. Scoring is deterministic and server-side. Scores describe selected affinities.
- Routes, all signed-in, under `/v1/profile/style-quiz`: GET definition, POST `/preview`, PUT confirm, DELETE clear (204). The web app proxies each under `/api/profile/style-quiz`.
- Stored as the `personal_style` fact: quiz version, confirmed answers, confirmation timestamp, derived affinities, preferred and avoided details. A profile without it stays valid. The quiz is independent of first-run onboarding.
- Confirming replaces the previous result in one save; exiting leaves the prior confirmed result in place.
- Reuse onboarding's Motion presets (`apps/web/lib/motion.ts`) and its reduced-motion behaviour (`MotionProvider`, `reducedMotion="user"`).
- Layer rules hold (`just lint-imports`): `domain` imports only stdlib, pydantic and `platform.errors`.
- Commits are plain conventional messages (`feat:`, `test:`, `docs:`) with no attribution trailer. The PR title is conventional too.
- Run Python tests with `uv run --locked pytest <path>`; web tests with `pnpm --dir apps/web vitest run <file>`; full gates are `uv run --locked pytest`, `just lint-imports` and `pnpm --dir apps/web lint && pnpm --dir apps/web test && pnpm --dir apps/web build`.

## Review Focus

- A client with an older definition posts an option id the server no longer knows: it gets a 422 problem response, never a 500 and never a save (Task 1, Task 4).
- A retake the shopper abandons or fails to save leaves the prior confirmed result exactly as it was (Task 3, Task 6).
- A profile saved before this change, with no `personal_style` key, loads, views and saves unchanged (Task 2).
- An option both liked and avoided, such as a silhouette selected in question 3 and avoided in question 8, is refused instead of stored as a contradiction (Task 1).
- A double click on Confirm saves once and shows one result (Task 6).
- An option with no manifest entry, or a manifest `src` that fails to load, still renders a labelled tile (Task 6, Task 7).

---

### Task 1: Quiz definition and scoring (domain)

**Files:**
- Create: `packages/api/src/coolhunter_api/domain/style_quiz.py`
- Modify: `packages/api/src/coolhunter_api/platform/errors.py` (add `InvalidStyleQuiz`)
- Test: `packages/api/tests/test_style_quiz.py`

**Interfaces:**
- Produces, in `domain/style_quiz.py` (all frozen pydantic models, `extra="forbid"`):
  - `Archetype = Literal["sporty","classic","elegant","romantic","creative","dramatic","magnetic"]`; `ARCHETYPES: tuple[Archetype, ...]` in that order; `QUIZ_VERSION = 1`
  - `Option(id: str, label: str, archetype: Archetype | None)`
  - `Question(id: str, prompt: str, required: bool, min_choices: int, max_choices: int, options: tuple[Option, ...])`
  - `QuizDefinition(version: int, questions: tuple[Question, ...])`; module constant `QUIZ: QuizDefinition`
  - `Answer(question_id: str, option_ids: tuple[str, ...])`
  - `Affinity(archetype: Archetype, percent: float)` (a float rounded to 2 places; pydantic would send a Decimal as a string)
  - `StyleResult(affinities: tuple[Affinity, ...], primary: tuple[Archetype, ...], secondary: tuple[Archetype, ...], liked: tuple[str, ...], avoided: tuple[str, ...])`
  - `score_answers(answers: tuple[Answer, ...]) -> StyleResult`
- Produces, in `platform/errors.py`: `InvalidStyleQuiz(AppError)` with `status = 422`, `slug = "invalid-style-quiz"`.

**Content to build into `QUIZ`** (question ids, in order: `appearance`, `outfit`, `silhouette`, `details`, `colours`, `materials`, `aesthetics`, `avoid`):
- Option ids are `"<question id>.<slug>"`. Questions 1–4 have seven options each, one per archetype, slug = the archetype (`appearance.sporty`). Labels come from the spec table: appearance = "Desired appearance" word; outfit = `"<Appearance word> outfit"`; silhouette = "Silhouette"; details = "Details".
- `colours` (6): black-and-dark, neutral, earthy, pastel, vibrant, jewel. `materials` (10): leather, denim, cotton, linen, wool, cashmere, silk-satin, velvet, lace, technical. `aesthetics` (10): minimalist, streetwear, gothic, punk-rock, bohemian, preppy, vintage, quiet-luxury, athleisure, avant-garde. These options have `archetype=None`.
- `avoid` reuses existing ids rather than defining new ones: its options are every option of `colours`, `materials` and `aesthetics`, plus the seven `silhouette.*` options. It has `max_choices=3` in total.
- Prompts and the remaining labels are drafted by the implementer, plain and short.

- [ ] **Step 1: Write the failing tests** in `test_style_quiz.py`, using these names and the listed assertions:
  - `test_the_quiz_has_eight_questions_in_order`: ids equal the eight above; the first four are `required` with `min_choices=1, max_choices=3`; the rest are optional with `min_choices=0, max_choices=3`.
  - `test_each_required_question_has_one_option_per_archetype_in_spec_order`
  - `test_optional_questions_hold_the_specs_options`: counts 6, 10 and 10.
  - `test_option_ids_are_unique_and_avoid_only_reuses_existing_ids`
  - `test_a_question_splits_its_25_percent_between_its_selections`: appearance picks sporty and classic, so each gets 12.5 from that question.
  - `test_one_archetype_in_all_four_questions_scores_100`
  - `test_a_tie_is_kept_and_both_are_primary`: sporty and classic tied on top gives `primary == ("sporty", "classic")` and equal percents.
  - `test_secondary_is_the_next_distinct_nonzero_score_and_ties_stay`
  - `test_all_seven_affinities_are_returned_highest_first_then_spec_order`
  - `test_a_three_way_split_does_not_invent_a_difference`: three selections give exactly equal percents (compute with `fractions.Fraction`, round only at the end).
  - `test_scoring_does_not_depend_on_answer_or_option_order`
  - `test_liked_collects_silhouette_free_optional_picks_and_avoided_the_avoid_picks`
  - Refusals, each raising `InvalidStyleQuiz`: unknown question id; unknown option id; an option of another question; duplicate option in a question; duplicate question; a required question missing or empty; four selections; an optional question with four; an id both liked (`silhouette`, `colours`, `materials` or `aesthetics`) and avoided.
- [ ] **Step 2: Run to verify failure:** `uv run --locked pytest packages/api/tests/test_style_quiz.py -q`. Expected: collection error (module missing).
- [ ] **Step 3: Implement** `domain/style_quiz.py` and `InvalidStyleQuiz`. Scoring runs on `Fraction` (25/len(selected) per archetype per required question) and rounds to 2 places at the end. Ties compare the exact fractions. `primary` is every archetype with the maximum score. `secondary` is every archetype with the next lower non-zero score (empty if none). `liked` holds the option ids from `colours`, `materials` and `aesthetics`, in definition order, plus none from the required questions. `avoided` holds the `avoid` selections, in definition order.
- [ ] **Step 4: Run to verify pass** (same command) and `just lint-imports`. Expected: all pass, contracts kept.
- [ ] **Step 5: Commit** `git add packages/api docs/superpowers/plans && git commit -m "feat: add the style quiz definition and scoring"`

---

### Task 2: The `personal_style` fact on the profile

**Files:**
- Modify: `packages/api/src/coolhunter_api/domain/profile.py` (`FactKind`, `FACT_KINDS`, `STALENESS`, `Fact`, `_FIELD`, `Profile`)
- Modify: `packages/api/src/coolhunter_api/infrastructure/stylist.py` (`_KIND_WORDS`)
- Modify: `packages/api/src/coolhunter_api/entrypoints/shopper_graph.py:113` (`_FORGET_ALL_KINDS`)
- Test: `packages/api/tests/test_profile.py`, `packages/api/tests/test_forget_me.py`, and one case in the existing stylist grounding tests (find with `grep -ln grounded packages/api/tests`)

**Interfaces:**
- Consumes: `Answer`, `StyleResult`, `QUIZ_VERSION` from Task 1.
- Produces: `PersonalStyleFact(version: int, answers: tuple[Answer, ...], result: StyleResult, confirmed_at: AwareDatetime)` in `domain/profile.py`, and `Profile.personal_style: PersonalStyleFact | None = None`. `"personal_style"` is a `FactKind` and is in `FACT_KINDS`; its `STALENESS` is `None` (like colour).

- [ ] **Step 1: Write failing tests**:
  - `test_a_profile_with_a_personal_style_is_not_empty`
  - `test_set_stamps_confirmed_at_and_replaces_the_previous_result`
  - `test_forget_clears_personal_style_and_leaves_other_facts`
  - `test_personal_style_never_goes_stale`: `profile.stale(now + 10 years)` omits it.
  - `test_a_profile_json_without_personal_style_still_loads`: `Profile.model_validate({})` and a dict with only `gender` give `personal_style is None`.
  - `test_the_profile_round_trips_through_json_with_a_personal_style` (`model_dump(mode="json")` then `model_validate`).
  - In `test_forget_me.py`: `test_forget_me_removes_a_personal_style` (save a profile that has one, run forget, load: `Profile()`).
  - Stylist: `test_forgetting_the_style_quiz_is_grounded_by_its_own_words`: `_kinds(("personal_style",), "forget my style quiz", ())` returns it, and "same style" alone does not (that phrase belongs to `match`).
  - Graph: a case that "forget everything" still reads as forget-me when the intent names every kind except `country`, `gender`, `currency` and `personal_style`.
- [ ] **Step 2: Run to verify failure:** `uv run --locked pytest packages/api/tests/test_profile.py packages/api/tests/test_forget_me.py -q`.
- [ ] **Step 3: Implement.** Add `PersonalStyleFact`, the field, and the registrations. `_FIELD[PersonalStyleFact] = "personal_style"`. In `stylist._KIND_WORDS` add `"personal_style": ("style quiz", "style result", "style profile", "my style")`; do not reuse the bare word "style", which `match` owns. In `shopper_graph._FORGET_ALL_KINDS` subtract `"personal_style"` as well, so "forget me" does not newly require the model to name it. Leave `Profile.summary()` unchanged.
- [ ] **Step 4: Run to verify pass:** the whole API suite, `uv run --locked pytest -q`, because `FactKind` also feeds `gateway_intent` and the intent evals' unit tests.
- [ ] **Step 5: Commit** `git commit -am "feat: store the personal style as a profile fact"`

---

### Task 3: The StyleQuiz service and the profile view

**Files:**
- Create: `packages/api/src/coolhunter_api/application/style_quiz.py`
- Modify: `packages/api/src/coolhunter_api/application/profile_settings.py` (`PersonalStyleView`, `ProfileView.personal_style`, `_view`)
- Modify: `packages/api/src/coolhunter_api/container.py` (provider `style_quiz`)
- Test: `packages/api/tests/test_style_quiz_service.py`, `packages/api/tests/test_profile_settings.py`

**Interfaces:**
- Consumes: `QUIZ`, `Answer`, `StyleResult`, `score_answers` (Task 1); `PersonalStyleFact` (Task 2); `ProfileStore`, `Clock`.
- Produces:
  - `PersonalStyleView(version: int, confirmed_at: datetime, affinities: tuple[Affinity, ...], primary, secondary, liked, avoided)` in `profile_settings.py`, and `ProfileView.personal_style: PersonalStyleView | None`.
  - `StyleQuiz(profiles: ProfileStore, clock: Clock)` with `definition() -> QuizDefinition`, `preview(answers: tuple[Answer, ...]) -> StyleResult`, `async confirm(user_key: str, answers: tuple[Answer, ...]) -> PersonalStyleView`, `async clear(user_key: str) -> None`.

- [ ] **Step 1: Write failing tests** (use `Rig` and `asyncio.run` as `test_profile_settings.py` does, with `InMemoryProfileStore`, `FakeClock(NOW)`):
  - `test_definition_is_the_quiz`
  - `test_preview_scores_without_saving`: `profiles.saves` stays empty.
  - `test_confirm_saves_the_fact_with_the_clock_time_and_returns_the_view`
  - `test_confirm_replaces_the_previous_result_in_one_save`: two confirms, `len(saves)` grows by one each, the second result wins.
  - `test_an_invalid_confirm_saves_nothing_and_keeps_the_old_result`: after a good confirm, a bad one raises `InvalidStyleQuiz` and the stored fact is unchanged.
  - `test_confirm_keeps_every_other_fact`
  - `test_clear_removes_only_the_style` and `test_clear_on_an_empty_profile_is_a_no_op`
  - `test_the_profile_view_carries_personal_style_or_none`
- [ ] **Step 2: Run to verify failure:** `uv run --locked pytest packages/api/tests/test_style_quiz_service.py -q`.
- [ ] **Step 3: Implement.** `confirm` loads the profile, scores (raising before any save), calls `profile.joined(now).set(PersonalStyleFact(...), now)`, saves once, returns the view. `clear` is a no-op when nothing is held, otherwise one save. Add `style_quiz = providers.Singleton(StyleQuiz, profiles=adapters.profiles, clock=platform.clock)` beside `profile_settings`.
- [ ] **Step 4: Run to verify pass:** the two test files, then `just lint-imports`.
- [ ] **Step 5: Commit** `git commit -am "feat: add the style quiz service and show it in the profile view"`

---

### Task 4: The `/v1/profile/style-quiz` routes

**Files:**
- Modify: `packages/api/src/coolhunter_api/entrypoints/profile_api.py` (routes, `AnswersBody`)
- Modify: `packages/api/src/coolhunter_api/entrypoints/shopper_api.py` (`Wiring.style_quiz`, the wiring line near `profile_settings=`, and the route list in the module docstring)
- Test: `packages/api/tests/test_shopper_api.py` (follow its existing profile-route cases)

**Interfaces:**
- Consumes: `StyleQuiz` (Task 3).
- Produces: `GET /v1/profile/style-quiz` → `QuizDefinition`; `POST .../preview` body `{answers: [{question_id, option_ids}]}` → `StyleResult`; `PUT .../style-quiz` same body → `PersonalStyleView`; `DELETE .../style-quiz` → 204. `AnswersBody` bounds `answers` at 8 items.

- [ ] **Step 1: Write failing tests** with the file's existing client fixtures:
  - `test_style_quiz_routes_need_a_sign_in` (all four, 401)
  - `test_get_returns_the_definition`
  - `test_preview_returns_scores_and_saves_nothing`
  - `test_put_saves_and_the_profile_then_shows_it` (GET `/v1/profile` carries `personal_style`)
  - `test_put_with_an_unknown_option_is_a_422_problem_and_saves_nothing`
  - `test_put_with_nine_answers_is_rejected`
  - `test_delete_clears_and_is_204`
  - `test_another_users_style_is_not_visible` (two keys)
- [ ] **Step 2: Run to verify failure:** `uv run --locked pytest packages/api/tests/test_shopper_api.py -k style_quiz -q`.
- [ ] **Step 3: Implement** the four handlers inside `profile_router`, with the same `User` dependency and `wiring_of(request)` pattern as the colour-study handlers. Add the route lines to the docstring.
- [ ] **Step 4: Run to verify pass:** `uv run --locked pytest -q` and `just lint-imports`.
- [ ] **Step 5: Commit** `git commit -am "feat: add the style quiz routes"`

---

### Task 5: Web client layer and proxies

**Files:**
- Create: `apps/web/lib/style-quiz.ts`, `apps/web/app/api/profile/style-quiz/route.ts`, `apps/web/app/api/profile/style-quiz/preview/route.ts`
- Modify: `apps/web/lib/profile.ts` (`PersonalStyleView`, `ProfileView.personal_style`, `parseProfile`), `apps/web/tests/profile-fixture.ts`
- Test: `apps/web/tests/style-quiz.test.ts`, `apps/web/tests/profile.test.ts`, `apps/web/tests/profile-routes.test.ts`, `apps/web/tests/routes.test.ts`

**Interfaces:**
- Produces in `lib/style-quiz.ts`: types `Archetype`, `QuizOption`, `QuizQuestion`, `QuizDefinition`, `QuizAnswers = Record<string, string[]>`, `StyleResult`; `parseQuizDefinition(raw: unknown): QuizDefinition`; `parseStyleResult(raw: unknown): StyleResult`; `toWire(answers: QuizAnswers): {answers: {question_id: string; option_ids: string[]}[]}`; a client `styleQuizApi` with `definition()`, `preview(answers)`, `confirm(answers)`, `clear()` that call `/api/profile/style-quiz…` and throw `ProblemError` on a problem response (follow the fetch helpers already in `lib/profile.ts`).
- Produces in `lib/profile.ts`: `PersonalStyleView = StyleResult & {version: number; confirmed_at: string}` and `ProfileView.personal_style: PersonalStyleView | null` (parsed with the same strict `record`/`list` helpers; a missing key reads as `null`).

- [ ] **Step 1: Write failing tests:** parsers accept the API's shapes and reject a bad archetype, a missing `percent`, a non-array; `toWire` snake-cases ids; `parseProfile` reads `personal_style` as `null` when absent and as a value when present; the route test gains `[styleQuiz.GET, "GET", "/v1/profile/style-quiz"]`, `PUT`, `DELETE`, and `[preview.POST, "POST", "/v1/profile/style-quiz/preview"]`; `routes.test.ts` asserts `/profile/style-quiz` and `/api/profile/style-quiz` are not public. Update `profile-fixture.ts` so every existing fixture carries `personal_style: null`.
- [ ] **Step 2: Run to verify failure:** `pnpm --dir apps/web vitest run tests/style-quiz.test.ts tests/profile.test.ts tests/profile-routes.test.ts`.
- [ ] **Step 3: Implement.** The two route files export `GET`/`PUT`/`DELETE` and `POST` via `toShopper(request, profilePath("/style-quiz"…))`, with `dynamic = "force-dynamic"` as the other profile routes do.
- [ ] **Step 4: Run to verify pass:** `pnpm --dir apps/web test && pnpm --dir apps/web lint`.
- [ ] **Step 5: Commit** `git commit -am "feat: add the style quiz client and proxies"`

---

### Task 6: Quiz controller and image manifest

**Files:**
- Create: `apps/web/lib/style-quiz-controller.ts`, `apps/web/lib/style-quiz-images.ts`, `apps/web/lib/style-quiz-manifest.json`
- Test: `apps/web/tests/style-quiz-controller.test.ts`, `apps/web/tests/style-quiz-images.test.ts`, `packages/api/tests/test_style_quiz.py` (one guard test)

**Interfaces:**
- Consumes: `QuizDefinition`, `QuizAnswers`, `StyleResult` (Task 5).
- Produces in the controller (React-free, subscribe/state like `ProfileController`):
  - `QuizPhase = "question" | "result" | "saved" | "exited"`
  - `QuizState = {phase: QuizPhase; index: number; direction: 1 | -1; answers: QuizAnswers; result: StyleResult | null; busy: boolean; error: string | null; notice: string | null}` (`notice` works as in `onboarding-controller.ts`)
  - `new StyleQuizController(definition: QuizDefinition, deps: {preview(a: QuizAnswers): Promise<StyleResult>; confirm(a: QuizAnswers): Promise<unknown>})` with `subscribe`, `toggle(questionId, optionId)`, `count(questionId): number`, `canNext(): boolean`, `nextLabel(): "Next" | "Skip" | "Finish"`, `next()`, `back()`, `review()`, `exit()`, `confirm()`, `dispose()`.
  - `nextLabel` follows onboarding's footer: "Skip" on an optional question with no picks, "Finish" on the last question once something is picked, otherwise "Next". There is no separate Skip link; Next at zero picks is the skip.
- Produces in `style-quiz-images.ts`: `styleQuizImage(optionId: string, label: string): {src: string | null; alt: string}`; `materialTexture(optionId: string): string | null`, the CSS `background` value for a `materials.*` option (leather, denim, cotton, linen, wool, cashmere, silk-satin, velvet, lace, technical), `null` for any other id.
- The manifest JSON maps an option id to `{alt: string, src: string | null}`, with `src: null` for every placeholder.

- [ ] **Step 1: Write failing tests** for the controller:
  - `toggle` selects and deselects; a pick beyond `max_choices` is ignored; `count` follows.
  - `canNext` is false until a required question has one pick and true for an optional one at zero.
  - `next` on a required question with no pick does nothing; `next` on the last question calls `preview` once and moves to `result`; a failed `preview` stays on the question with `error` set.
  - `nextLabel` is "Next" on a required question, "Skip" on an optional one with zero picks, "Next" on an optional one with picks, and "Finish" on question 8 with picks.
  - A successful `confirm` sets `notice` to "Style saved" and phase `saved`; a failed one sets neither.
  - `back` from question 1 does nothing; `back` keeps picks; `direction` is 1 forward, -1 back.
  - `review` from the result returns to question 1 with every pick kept.
  - `confirm` calls `confirm` once even when called twice while `busy`, then sets `saved`; a failed confirm keeps `result` and sets `error`.
  - `exit` sets `exited` and never calls `confirm`.
  - `dispose` drops a late preview, so the state stops changing.

  And for images: a known id returns its alt; an unknown id returns a fallback alt built from the label and `src: null`; `materialTexture` returns a non-empty string for each of the ten material ids and `null` for an archetype id.
- [ ] **Step 2: Run to verify failure:** `pnpm --dir apps/web vitest run tests/style-quiz-controller.test.ts tests/style-quiz-images.test.ts`.
- [ ] **Step 3: Implement** the controller and the images module. Generate the manifest from the API definition so the two cannot start out different: `uv run --locked python -c "…"` printing `{option.id: {"alt": f"Placeholder for {option.label}", "src": null}}` for every option in `QUIZ` (54 entries; `avoid` adds none), written to `apps/web/lib/style-quiz-manifest.json`. Dropping real photos in later means setting `src` and `alt` in that file.
- [ ] **Step 4: Add the drift guard** `test_every_quiz_option_has_a_manifest_entry` to `test_style_quiz.py`: it reads `apps/web/lib/style-quiz-manifest.json` relative to the repo root and asserts its keys equal the set of option ids in `QUIZ`. Run `uv run --locked pytest packages/api/tests/test_style_quiz.py -q` and the web tests; expected pass.
- [ ] **Step 5: Commit** `git add -A apps/web packages/api && git commit -m "feat: add the style quiz controller and image manifest"`

---

### Task 7: The quiz screen

**Files:**
- Create: `apps/web/app/profile/style-quiz/page.tsx`, `apps/web/components/style-quiz/style-quiz-flow.tsx`, `apps/web/components/style-quiz/question-step.tsx`, `apps/web/components/style-quiz/result-reveal.tsx`, `apps/web/components/style-quiz/quiz-image.tsx`, `apps/web/lib/use-style-quiz.ts`
- Test: none for components (the repo's web tests cover logic, not rendering); verified by typecheck, lint, build and a manual run

**Interfaces:**
- Consumes: `StyleQuizController`, `styleQuizApi`, `styleQuizImage`, `materialTexture`; `transitions`, `variants`, `staggerDelay` from `lib/motion.ts`.
- Produces: `StyleQuizFlow({definition}: {definition: QuizDefinition})`, the client component the page renders; `useStyleQuiz(definition)` returning `{state, controller}`.

- [ ] **Step 1: Implement the page** as a server component like `app/profile/page.tsx`: `auth()` then redirect to `/sign-in`; `currentProfile()`, and `ProfileLoadErrorPage` when null; `redirect("/onboarding")` when `shouldOnboard(profile)`. Fetch the definition from the shopper API on the server with the same `forward` helper `fetchProfile` uses, and fall back to an error page on failure.
- [ ] **Step 2: Implement the screen** in the shape of `OnboardingScreen`: a header with "Question N of 8" on the left and an underlined Exit link on the right (the slot onboarding gives "Skip to dashboard"), a `role="progressbar"` bar animated with `transitions.step`, a body in `AnimatePresence mode="popLayout"` sliding with `variants.step` by `state.direction`, and a footer with Back (disabled on question 1) and one Next button labelled by `controller.nextLabel()`, with no separate Skip link. The heading takes focus on each step (the same effect as `OnboardingScreen`), and under it sit a short hint ("Pick 1 to 3") and an `aria-live="polite"` counter ("2 of 3 selected") in small neutral text.
  - **Cards** copy `GenderCards`: `motion.button` with `aria-pressed`, `rounded-2xl`, `bg-neutral-200` and a soft shadow; the picked card turns `bg-neutral-800 text-white` (dark: inverted) and animates `y: -6, scale: 1.04`, hover `y: -3`, tap `scale: 0.97`, all with `transitions.card`. Once the limit is reached the unpicked cards dim and ignore clicks.
  - **Tile art** (`QuizImage`) renders the manifest `src` through `next/image` when set, and otherwise the placeholder tile, which falls back to the label-only tile on image error. The placeholder look is decided: questions 1–4 show a Phosphor duotone icon on a neutral tile (the onboarding gender-card look); question 6 (materials) shows a CSS texture from `materialTexture` instead of an icon; question 5 (colours) shows a plain colour swatch. Icons are the Phosphor duotone set already used in `components/profile/icons.tsx` (add the new ones there, same `weight="duotone"` wrapper pattern, MIT licence already recorded). The option-id-to-icon map lives next to `QuizImage`: question 1 uses Barbell (sporty), Watch (classic), Diamond (elegant), FlowerTulip (romantic), Palette (creative), Lightning (dramatic) and Magnet (magnetic); question 2 uses garment icons (Sneaker, TShirt, Dress, Flower, Scissors, Skull, Handbag in archetype order); questions 3 and 4 reuse the question 1 icon for the same archetype. An id with no mapping renders the label-only tile.
  - **Question 8** is grouped chips (Colours, Materials, Silhouettes, Aesthetics). A chip already liked in an earlier question is shown struck through and disabled.
  - **`ResultReveal`** shows the primary and secondary archetypes in a charcoal badge (revealed with `variants.reveal`), all seven scores as labelled bars staggered with `staggerDelay`, the liked and avoided picks, and the buttons Review answers, Confirm and Exit.
  - On `saved`, show `state.notice` ("Style saved") as the same fixed bottom toast `OnboardingScreen` uses for its notice, then `router.replace("/profile")`; on `exited`, replace straight away.
- [ ] **Step 3: Verify:** `pnpm --dir apps/web lint && pnpm --dir apps/web build`. Expected: clean.
- [ ] **Step 4: Manual check** with `just shopper up`: sign in, open `/profile/style-quiz`, answer all eight with the keyboard only, check the counter and limits, Back keeps picks, Exit leaves the profile unchanged, Confirm lands on `/profile`, and with the OS "reduce motion" setting on there are no slides. Record what was checked in the commit message body.
- [ ] **Step 5: Commit** `git add -A apps/web && git commit -m "feat: add the style quiz screen"`

---

### Task 8: The My Style row

**Files:**
- Modify: `apps/web/components/profile/profile-page.tsx`, `apps/web/components/profile/icons.tsx` (a `CoatHanger` icon from `@phosphor-icons/react`, duotone like the others, as the My Style row's icon), `apps/web/lib/profile-summary.ts`
- Create: `apps/web/components/profile/style-row-actions.tsx`
- Test: `apps/web/tests/profile-summary.test.ts`

**Interfaces:**
- Consumes: `ProfileView.personal_style`, `styleQuizApi.clear` (Task 5).
- Produces in `profile-summary.ts`:
  - `styleSummary(style: PersonalStyleView | null): string | null`, the primary archetypes joined with " · " (capitalised), or `null` when none; it is the row's one-line summary.
  - `archetypeLabel(archetype: Archetype): string`, the capitalised name ("Classic").
  - `ARCHETYPE_BLURBS: Record<Archetype, string>`, one short line per archetype from the spec table, "appearance · silhouette · details" (for example Classic: "Timeless · tailored · traditional patterns"; Elegant: "Sophisticated · refined and clean · understated finishes"). Copy all seven from the spec's table.
  - `styleLabels(style: PersonalStyleView): {primary: {name: string; blurb: string}[]; secondary: string[]; liked: string[]; avoided: string[]}`, with the option ids in `liked` and `avoided` turned into readable labels ("quiet-luxury" becomes "Quiet luxury").

- [ ] **Step 1: Write failing tests:** `styleSummary(null)` is `null`; one primary gives "Classic"; a tie gives "Classic · Elegant"; the order follows `primary`. `ARCHETYPE_BLURBS` has all seven archetypes. `styleLabels` gives each primary its name and blurb, lists the secondary archetypes by name, and turns `colours.pastel`, `materials.silk-satin` and `aesthetics.quiet-luxury` into "Pastel", "Silk & satin" and "Quiet luxury".
- [ ] **Step 2: Run to verify failure:** `pnpm --dir apps/web vitest run tests/profile-summary.test.ts`.
- [ ] **Step 3: Implement.** Add a `My Style` `ProfileRow` after the colour row. When a result exists its body is a labelled drawer, like the colour row's (a large season name over labelled swatches): a small uppercase label "Your style" over the primary styles in large text (`text-lg font-semibold`, "Classic · Elegant"), one line per primary style with its name and `ARCHETYPE_BLURBS` line, then the labelled groups "Also leaning toward" (secondary, omitted when empty), "You like" and "You avoid" (each omitted when empty) as small tags, then the actions: a `Link` to `/profile/style-quiz` labelled "Take the quiz" or "Retake", and, when a result exists, a "Clear my style" button. Like the colour row's Redo action (`redo-study-dialog.tsx`), it opens a confirm dialog ("Clear your style? This deletes your quiz answers and results. You can retake the quiz any time.") built on the same `Modal`, and only the dialog's Clear calls `styleQuizApi.clear()` then `refresh()`. Retake needs no dialog, because nothing changes until the quiz is confirmed. An empty row says None with the Add tag (`ProfileRow` already does). Do not change `incompleteFor`; the quiz does not count towards onboarding.
- [ ] **Step 4: Run to verify pass:** `pnpm --dir apps/web test && pnpm --dir apps/web lint`.
- [ ] **Step 5: Commit** `git add -A apps/web && git commit -m "feat: show My Style on My Profile"`

---

### Task 9: Privacy notice, docs and final checks

**Files:**
- Modify: `apps/web/app/privacy/page.tsx` (the "Your profile" retention list around lines 81–106), `docs/app.md` (where it lists the profile routes, or "Run it locally" neighbours; find with `grep -n "colour-study" docs/app.md`)
- Test: none (copy and docs); run the full gates

- [ ] **Step 1: Update the privacy copy.** The profile list gains "your style quiz answers and the style results they produce". The deletion paragraph keeps saying everything in the profile is removed, and says so for the style result. The quiz photos are placeholders, so no photographer credit is added now (credits go in `landing-images.ts` style when real photos arrive).
- [ ] **Step 2: Update `docs/app.md`** with the four routes and one sentence on how to swap a placeholder for a photo (edit `apps/web/lib/style-quiz-manifest.json`, add the file under `apps/web/public/style-quiz/`).
- [ ] **Step 3: Full gates:** `uv run --locked pytest -q`, `just lint-imports`, `pnpm --dir apps/web lint`, `pnpm --dir apps/web test`, `pnpm --dir apps/web build`. Expected: all green.
- [ ] **Step 4: Commit** `git commit -am "docs: disclose the style quiz in the privacy notice and docs"`
- [ ] **Step 5: Open the PR** with a conventional title such as `feat: personal style quiz`; the body notes that ranking and recommendation behaviour are deliberately left for a follow-up plan.
