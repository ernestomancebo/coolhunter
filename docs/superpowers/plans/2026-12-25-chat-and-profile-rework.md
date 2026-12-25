# Chat and My Profile rework Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Chat and My Profile a collapsible shell, a chat empty state that shows progress and starter prompts, and matching progress wording, with load animation on every new piece.

**Architecture:** One shared progress helper over `ProfileView` feeds the sidebar dot, the chat empty state and the profile strip. `DashboardShell` gains nav config, a collapsed rail (cookie-backed) and the user menu. The chat empty state is a client component fed by props computed in the server page; starter prompts come from a pure function. Four PRs, merged in order.

**Tech Stack:** Next.js 16, React 19, Tailwind v4 tokens, `motion/react`, assistant-ui 0.15.38, Clerk, vitest (static markup, `environment: node`), eslint, biome format.

**Spec:** `docs/superpowers/specs/2026-12-25-chat-and-profile-rework-design.md`

## Global Constraints

- All work in `apps/web`; no API or database change.
- Work in the worktree `/Users/ernesto/work/oss/coolhunter-vision/.worktrees/chat-rework`. Never use bare `git stash`. Do not push until the user confirms.
- Commits and PR bodies carry no attribution, no "Generated with" line, no session link and no `Co-Authored-By`. Use `GH_TOKEN=$(gh auth token --user ernestomancebo)` for `gh`.
- Each PR branches from the then-current `origin/master` and is merged before the next starts.
- Progress wording is exactly "Your profile · 4 of 6" (middle dot, U+00B7); complete reads "Your profile · complete". No "Style DNA", no streak, no score, no disabled milestone cards.
- Nav items are at least 44px tall. Selected item is `bg-fg text-bg`. Buttons use `rounded-tile`, pills only for chips.
- Collapsed rail is 4rem wide, open is 16rem. Cookie name `sidebar`, value `collapsed` or `open`.
- Motion: only `transitions`, `variants` and `staggerDelay` from `lib/motion` (tweens, 0.4s at most). Reduced motion is already handled by `MotionConfig reducedMotion="user"`.
- Starter prompts, in rule order: colour known "Which colours suit me best?"; fragrance quiz done "Suggest a perfume like my favourites."; at least one size saved "Show me a jacket in my size."; style quiz done "Find me something that fits my style."; always "Help me find a perfume I'd love."; always "What can you help me with?". The first three that apply are shown.
- Gates per PR: `pnpm lint` and `pnpm test` in `apps/web` pass.
- Release type: PR titles use `feat(web)`. The version release-please proposes is not a concern for these PRs; do not add `Release-As:` footers or change the release config.

## Review Focus

- Profile read fails (`currentProfile()` null): chat opens with the old copy and no strip, cards or prompts. Test in Task 7.
- Cookie missing or garbage: the sidebar renders open. Test in Task 3.
- The shared helper and the old `ProfileBody` computation disagree on what "done" means. Test in Task 1 against fixtures.
- Every profile, even an empty one, gets between two and three prompts, never a duplicate. Test in Task 5.
- `/profile` has no chat runtime: its collapsed rail must render a New chat link and call no runtime hook. Test in Task 4.
- Entrance animation replaying when the thread list updates. Checked in the browser in Task 7.

---

## PR 1: Shell and navigation (branch `feat/web-shell-rail`)

Setup once: `git switch -c feat/web-shell-rail` in the worktree, then commit the spec and this plan: `git add docs/superpowers && git commit -m "docs: design and plan for the chat and profile rework"`.

### Task 1: One progress source

**Files:**
- Modify: `apps/web/lib/profile-progress.ts`
- Modify: `apps/web/lib/dashboard.ts`
- Modify: `apps/web/components/profile/profile-page.tsx` (the `progress` computation in `ProfileBody`)
- Test: `apps/web/tests/profile-progress.test.ts`, `apps/web/tests/dashboard-shell.test.ts`

**Interfaces:**
- Produces: `profileDone(view: ProfileView): Record<ProfilePartKey, boolean>` and `progressFor(view: ProfileView): ProfileProgress` in `lib/profile-progress.ts`. Predicates are the ones `ProfileBody` uses today: `genderLabel(view.gender) !== null`, `sizesSummary(fromProfile(view.sizes)) !== null`, `view.colour !== null`, `view.personal_style !== null`, `view.fragrance !== null`, `locationSummary(view.country, view.currency) !== null`.
- Produces: `incompleteFor(view)` keeps its signature and `Gap[] | null` result but derives gaps from `profileDone`.

- [ ] **Step 1: Write failing tests** in `profile-progress.test.ts`: `profileDone` on `profile()` is all false; with gender, one size, colour, country and currency set it marks exactly those four; `progressFor` of a fully filled profile is `complete`. Add a test that `progressFor(view)` equals what the old inline map produced for three fixtures (empty, partial, full).
- [ ] **Step 2: Run** `pnpm vitest run tests/profile-progress.test.ts`; expect FAIL (`profileDone` not exported).
- [ ] **Step 3: Implement** both functions in `lib/profile-progress.ts`; swap `ProfileBody`'s inline map for `progressFor(profile)`. Keep `profileProgress` as is.
- [ ] **Step 4: Rewrite `incompleteFor`** so gaps come from `profileDone`: the four steps (gender, sizes, colour, location mapped to the existing `"shopping"` gap) count only when `view.onboarding.signal` is true; style and fragrance count only when `view.onboarding.onboarded` is set; result ordered by `ORDER`, null when empty. Update the `incompleteFor` tests in `dashboard-shell.test.ts` to build profiles from facts (gender, sizes, colour, country, currency) instead of the API `incomplete` list; keep the "quiet until onboarded" and "null profile" cases.
- [ ] **Step 5: Run** `pnpm vitest run tests/profile-progress.test.ts tests/dashboard-shell.test.ts tests/profile-page.test.ts`; expect PASS.
- [ ] **Step 6: Commit** `git commit -am "refactor(web): derive the sidebar flag and the strip from one helper"`.

### Task 2: Nav config, icons and 44px items

**Files:**
- Create: `apps/web/lib/nav.ts`
- Modify: `apps/web/components/profile/icons.tsx` (add `ChatCircle`, `SidebarSimple` in the file's duotone/bold pattern)
- Modify: `apps/web/components/dashboard-shell.tsx`
- Test: `apps/web/tests/dashboard-shell.test.ts`

**Interfaces:**
- Produces: `export type NavKey = "chat" | "profile"` and `export const NAV_ITEMS: readonly { key: NavKey; label: string; href: string }[]` (Chat `/chat`, My Profile `/profile`). Icons are mapped to keys inside the shell, not in `lib/nav.ts`, so the lib stays free of React.

- [ ] **Step 1: Write failing tests**: `NAV_ITEMS` keys and hrefs; shell markup contains one link per item, the active one has `aria-current="page"`, and each link has `min-h-11`.
- [ ] **Step 2: Run** the file; expect FAIL.
- [ ] **Step 3: Implement** `lib/nav.ts`, the two icons, and render links from `NAV_ITEMS` with an icon before the label. The amber dot and ring stay on the profile item.
- [ ] **Step 4: Run** `pnpm vitest run tests/dashboard-shell.test.ts`; expect PASS.
- [ ] **Step 5: Commit** `feat(web): nav items from one config, with icons`.

### Task 3: Collapsible rail with a cookie

**Files:**
- Create: `apps/web/lib/sidebar.ts`
- Modify: `apps/web/components/dashboard-shell.tsx`, `apps/web/app/chat/page.tsx`, `apps/web/app/profile/page.tsx`, `apps/web/components/profile/profile-page.tsx`, `apps/web/components/profile/profile-error.tsx`
- Test: `apps/web/tests/sidebar.test.ts`, `apps/web/tests/dashboard-shell.test.ts`

**Interfaces:**
- Produces in `lib/sidebar.ts`: `SIDEBAR_COOKIE = "sidebar"`, `isCollapsed(value: string | undefined): boolean` (true only for `"collapsed"`), `sidebarCookie(collapsed: boolean): string` (the `document.cookie` string: `sidebar=<value>; path=/; max-age=31536000; samesite=lax`).
- `DashboardShell` gains optional `collapsed?: boolean` (initial state, default false). `ProfilePage`, `ProfileLoadError` and `ProfileLoadErrorPage` gain the same optional prop and pass it on.

- [ ] **Step 1: Write failing tests**: `isCollapsed` is false for `undefined`, `""`, `"open"`, garbage and true for `"collapsed"`; `sidebarCookie(true)` contains `sidebar=collapsed` and `path=/`. Shell with `collapsed` renders `data-collapsed="true"`, a `title` on each nav link, no conversations slot content, and the label text inside an `sr-only` span; without it renders the conversations slot.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** `lib/sidebar.ts`. In the shell, keep `useState(collapsed)`; a desktop-only toggle button (`aria-expanded`, `aria-label` "Collapse sidebar" or "Expand sidebar", `SidebarSimple` icon) flips it and writes `document.cookie = sidebarCookie(next)`. Size the nav with classes, desktop only: `md:w-16` collapsed, `md:w-64` open, with `md:transition-[width] md:duration-[250ms] md:ease-in-out motion-reduce:transition-none` (the duration of `transitions.picker`; a motion-driven inline width would also apply on phones, where the nav is a full-width top row). Labels fade with `transition-opacity` on the same duration. The grid column becomes `md:grid-cols-[auto_minmax(0,1fr)]`.
- [ ] **Step 4: Wire the pages**: in both server pages read `(await cookies()).get(SIDEBAR_COOKIE)?.value`, pass `collapsed={isCollapsed(value)}`; `app/profile/page.tsx` passes it to `ProfileLoadErrorPage` and `ProfilePage` too.
- [ ] **Step 5: Run** `pnpm vitest run`; expect PASS. Then `pnpm lint`; expect clean.
- [ ] **Step 6: Commit** `feat(web): collapse the sidebar to an icon rail`.

### Task 4: User menu at the bottom, New chat in the rail

**Files:**
- Modify: `apps/web/components/dashboard-shell.tsx`, `apps/web/app/chat/page.tsx`, `apps/web/components/profile/profile-page.tsx`
- Create: `apps/web/components/new-chat-button.tsx`
- Test: `apps/web/tests/dashboard-shell.test.ts`

**Interfaces:**
- `DashboardShell` gains optional `newChat?: ReactNode`, rendered only when collapsed on desktop. Without it, collapsed renders `<Link href="/chat" aria-label="New chat" title="New chat">` with the `Plus` icon.
- Produces `NewChatButton()` (client): `ThreadListPrimitive.Root` wrapping `ThreadListPrimitive.New`, icon-only with `aria-label="New chat"` and `title="New chat"`.

- [ ] **Step 1: Write failing tests**: collapsed shell without `newChat` contains a link to `/chat` labelled "New chat" and no runtime hooks run (static render succeeds); collapsed shell with a `newChat` slot renders the slot instead of the link; open shell renders neither.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement**: move `UserButton` into the shell footer (`mt-auto`; on phones `ml-auto` at the end of the top row), `showName={!collapsed}`; remove `<UserButton />` and its import from the chat page header and the profile page header (the h1 stays). `chat/page.tsx` passes `newChat={<NewChatButton />}`.
- [ ] **Step 4: Run** `pnpm vitest run && pnpm lint`; expect PASS.
- [ ] **Step 5: Browser check** (use the `run` skill): collapse and expand on `/chat` and `/profile`, reload keeps the state without a jump, the user menu opens upward, New chat works in the rail, phone width keeps the top row with the menu at its end, dot and ring show on the profile icon when collapsed.
- [ ] **Step 6: Commit** `feat(web): user menu at the bottom of the sidebar, New chat in the rail`. Then ask the user whether to push and open PR 1.

---

## PR 2: Chat empty state and starter prompts (branch `feat/web-chat-empty-state`, from the merged master)

### Task 5: Starter prompts and destinations

**Files:**
- Create: `apps/web/lib/starter-prompts.ts`
- Modify: `apps/web/lib/profile-progress.ts`
- Test: `apps/web/tests/starter-prompts.test.ts`, `apps/web/tests/profile-progress.test.ts`

**Interfaces:**
- Produces `starterPrompts(view: ProfileView): string[]` (two to three entries, no repeats, order as in Global Constraints).
- Produces in `lib/profile-progress.ts`: `partHref(key: ProfilePartKey): string` (`style` to `/profile/style-quiz`, `fragrance` to `/profile/fragrance-quiz`, others to `/profile#<anchor>`) and `nextMove(progress: ProfileProgress): ProfileProgress["parts"][number] | null` (first part not done).

- [ ] **Step 1: Write failing tests**: an empty profile returns exactly the two always-prompts; a profile with only colour returns the colour prompt then the two always-prompts; a full profile returns the colour, fragrance and sizes prompts in that order; no result repeats a prompt. `partHref` for all six keys; `nextMove` returns the first missing part and null when complete.
- [ ] **Step 2: Run** `pnpm vitest run tests/starter-prompts.test.ts tests/profile-progress.test.ts`; expect FAIL.
- [ ] **Step 3: Implement** the three functions; the rules table is a const array of `{ when(view): boolean; text: string }`.
- [ ] **Step 4: Run**; expect PASS.
- [ ] **Step 5: Commit** `feat(web): starter prompts chosen from the profile`.

Note: the spec said "first three that apply"; an empty profile has only the two always-prompts, so the contract is "up to three". The spec is updated to say so.

### Task 6: Shared segments and the empty-state pieces

**Files:**
- Modify: `apps/web/components/profile/profile-progress.tsx` (extract `ProgressSegments({ progress }: { progress: ProfileProgress })`, used by `ProfileProgressStrip`; segments fill left to right with `scaleX` from 0 and `staggerDelay(index)`)
- Create: `apps/web/components/chat/profile-cards.tsx`, `apps/web/components/chat/starter-prompts.tsx`, `apps/web/components/chat/chat-empty-state.tsx`
- Test: `apps/web/tests/chat-empty-state.test.ts`

**Interfaces:**
- `ProfileCards({ progress }: { progress: ProfileProgress })`: a list of six `<a href={partHref(key)}>` cards (min 44px, `rounded-tile`), states done (check icon drawn with `pathLength`), next (the first undone, border `border-signal`, no looping pulse), to do. Entrance `variants.reveal` with `staggerDelay(index)`.
- `StarterPrompts({ prompts }: { prompts: string[] })`: a list of `ThreadPrimitive.Suggestion` buttons with `prompt={text}` and `send`, fading in after the cards (`delay = staggerDelay(6) + 0.1`). Returns null for an empty list.
- `ChatEmptyState({ progress, prompts }: { progress: ProfileProgress | null; prompts: string[] })`: heading "Your personal shopper"; the "forget me" sentence; when `progress` is null only the old copy; else the line `Your profile · ${done} of ${total}` with `ProgressSegments`, then (incomplete) a "Today's move" link to `partHref(nextMove(...).key)` labelled with the part's label, then `ProfileCards`, then `StarterPrompts`; when complete the line reads "Your profile · complete", no segments, no cards, no move.

- [ ] **Step 1: Write failing tests** (static markup, `StarterPrompts` mocked out by passing `prompts: []`): null progress renders the old copy and no "Your profile"; 4 of 6 renders "Your profile · 4 of 6", a "Today's move" link whose href is `partHref` of the first missing part, six card links in profile order with the right hrefs; complete renders "Your profile · complete" and no cards or move.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** the components. The strip and the cards animate on mount only (`initial`/`animate`, no keys that change on re-render).
- [ ] **Step 4: Run** `pnpm vitest run tests/chat-empty-state.test.ts tests/profile-progress.test.ts`; expect PASS.
- [ ] **Step 5: Commit** `feat(web): chat empty state with progress, cards and prompts`.

### Task 7: Wire the chat

**Files:**
- Modify: `apps/web/app/chat/page.tsx`, `apps/web/components/conversation.tsx`
- Test: `apps/web/tests/chat-empty-state.test.ts`

**Interfaces:**
- `Conversation({ progress, prompts }: { progress: ProfileProgress | null; prompts: string[] })`; `Thread` renders `<ChatEmptyState progress={progress} prompts={prompts} />` inside `ThreadPrimitive.Empty`.
- `chat/page.tsx` spreads `chatEmptyProps(profile)` into `Conversation`.

- [ ] **Step 1: Write a failing test.** `Conversation` needs the chat runtime, so test a pure helper instead: add `chatEmptyProps(profile: ProfileView | null): { progress: ProfileProgress | null; prompts: string[] }` in `lib/starter-prompts.ts`; assert it returns `{ progress: null, prompts: [] }` for null and the progress and prompts of the profile otherwise.
- [ ] **Step 2: Run**; expect FAIL. **Step 3: Implement** the helper and the wiring. **Step 4: Run** `pnpm vitest run && pnpm lint`; expect PASS.
- [ ] **Step 5: Browser check**: empty thread shows the strip, move, cards and prompts for an incomplete profile and prompts plus one line for a complete one; clicking a prompt sends it; entrances play once on load and do not replay when a conversation is added or deleted in the list; a profile read failure (stop the API) shows the old copy only; keyboard Tab order is strip, move, cards, prompts, composer.
- [ ] **Step 6: Commit** `feat(web): show the progress and starter prompts on an empty chat`. Then ask the user whether to push and open PR 2.

---

## PR 3: Thread header and result cards (branch `feat/web-thread-header`)

### Task 8: Header and Photo button

**Files:**
- Modify: `apps/web/app/chat/page.tsx`, `apps/web/components/conversation.tsx`
- Test: browser check only (the thread needs the runtime)

- [ ] **Step 1: Spike** (5 minutes): in `@assistant-ui/react` 0.15.38 check whether the current thread's title can be read in one hook call (`useThreadListItem` or `ThreadListItemPrimitive.Title` under the main thread). If yes, header shows it; if not, drop the title.
- [ ] **Step 2: Implement**: remove the visible "Coolhunter shopper" header; keep `<h1 className="sr-only">Coolhunter shopper</h1>`; if the spike succeeded render the thread title as a small `text-sm text-muted` line above the thread. Change the Photo button to the `ImageSquare` icon plus the visible label "Photo", keeping `aria-label="Add a photo"`.
- [ ] **Step 3: Run** `pnpm lint && pnpm test`; expect PASS. **Step 4: Browser check** at desktop and phone width: no double product name, h1 present, Photo still opens the file picker and attaches.
- [ ] **Step 5: Commit** `feat(web): quieter chat header, Photo button with an icon`.

### Task 9: One result-card pattern

**Files:**
- Modify: `apps/web/components/ui/result-card.tsx`
- Create: `apps/web/tests/result-card.test.ts`

- [ ] **Step 1: Write failing tests**: five reasons render three `li` items; zero reasons render no "Why it fits" list; the `action` node renders once and is the last child of the card body.
- [ ] **Step 2: Run** `pnpm vitest run tests/result-card.test.ts`; expect FAIL.
- [ ] **Step 3: Implement** `reasons.slice(0, 3)`. The two consumers (`fragrance-results.tsx`, `search-results-panel.tsx`) already pass a single action; confirm and leave them.
- [ ] **Step 4: Run** `pnpm vitest run && pnpm lint`; expect PASS.
- [ ] **Step 5: Commit** `fix(web): cap result card reasons at three`. Then ask the user whether to push and open PR 3.

---

## PR 4: Profile strip wording (branch `feat/web-profile-strip`)

### Task 10: Strip text, next step, motion

**Files:**
- Modify: `apps/web/components/profile/profile-progress.tsx`
- Test: `apps/web/tests/profile-progress.test.ts`

**Interfaces:**
- `ProfileProgressStrip` keeps its props. Heading line becomes `Your profile · ${done} of ${total}` or "Your profile · complete". A "Next: {label}" link (to `#${anchor}` with `glideToAnchor`) renders after the segments for the first undone part, fading in after the segment fill; none when complete. The "Still to do" chips stay.

- [ ] **Step 1: Update the strip tests**: old "N of 6 done" assertions become the new wording; add a test that the next link targets the first undone anchor and is absent when complete.
- [ ] **Step 2: Run**; expect FAIL. **Step 3: Implement.** **Step 4: Run** `pnpm vitest run && pnpm lint`; expect PASS.
- [ ] **Step 5: Browser check**: `/profile` strip reads the new wording, segments fill on load, the next link glides to its row, rows keep their order.
- [ ] **Step 6: Commit** `feat(web): profile strip reads "Your profile · N of 6" with a next step`. Then ask the user whether to push and open PR 4.

---

## Self-review notes

- Spec coverage: shell (Tasks 2 to 4), empty state and prompts (5 to 7), thread header and cards (8, 9), profile strip (10), motion (Tasks 3, 6, 10), shared source (Task 1), null profile (Task 7), cookie (Task 3).
- Starter prompt contract: spec said "first three that apply"; an empty profile has two applicable prompts, so the contract is "up to three" (Task 5 fixes the wording).
- Prompt wording still needs a manual run against the real agent before PR 2 is released; not a code task.
