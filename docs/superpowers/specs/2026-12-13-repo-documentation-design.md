# Repository documentation: a dossier in four areas

Status: design, agreed with the owner in conversation on 2026-12-13. Closes GitHub issue #12 ("Prepare and organise the documentation"). Marked "(call)" = decided by the assistant, not the owner; the owner can overturn any of them.

## Intent

The repository is public, and the shopper is live at coolhunter.app. Today the README is mostly setup for training the garment segmenter: about 70% of its 267 lines are dataset preparation, YOLO training and Vast.ai launchers, and the rest is local setup and deployment. A visitor can't tell what Coolhunter is, that it's live, or how the agent behind it works.

The documentation should read as a dossier. Someone landing on the repo should come away with:

- what problem Coolhunter solves;
- that it is a live project at coolhunter.app;
- where everything is in the repo;
- an understanding of the technology and the processes behind the agent: how it is built, how it is limited, how its models were chosen, what it remembers, and when a person has to confirm something.

## Audience

People landing on the repository from outside: curious engineers, potential users, reviewers of the project. They read the README first and follow one or two links. Contributors are a second audience, served by the run-locally and deploy sections of the Full-stack page and by the Experiments page.

## Goals

- A short README: what Coolhunter is and the problem it solves, a link to coolhunter.app, one diagram of how it works, and links to four areas.
- Four area pages, one each for Product, Agent, Full-stack app and Experiments.
- Every area says clearly what runs on coolhunter.app today and what is designed and evaluated but not live yet.
- Processes are documented as well as technology: how decisions are recorded (ADRs), how evals choose models, how a change ships (preview, staging on merge, production on release).
- The ADRs get an index; the glossary, ADRs, design specs and evals README stay where they are and are linked from the areas.

## Non-goals

- No docs website (considered, see Approaches; it can be built from these pages later).
- No change to product code, prompts, settings or workflows. Where the docs find a mismatch with the code, the docs describe the code as it is, and the mismatch is reported to the owner (as issue #32 was for the Colorist's routing).
- No rewrite of the ADRs, the design specs, `GLOSSARY.md`, `packages/api/evals/README.md` or `apps/web/README.md`, beyond fixing links that the moves below break.
- No new diagrams beyond the ones named below.

## Anti-goals (a failure even if every page exists)

- The docs describe the model-led agent (tool calls, hunts, its memory) as if it were live. Today the live chat is the routed graph (see Agent below).
- A secret, a token, a team slug, a project id, an email address or a user's data appears in a public page.
- The README grows back into a setup manual.
- Text is duplicated between pages so that two copies drift; each fact has one home and the others link to it.

## Constraints

- Plain markdown rendered by GitHub. Diagrams in Mermaid fenced blocks, which GitHub draws.
- The domain words of `GLOSSARY.md` (Router, Stylist, Colorist, profile, colour study, hunt, measurements, size, and so on), with their glossary meaning.
- The repo's writing style: plain, short sentences; no marketing language.
- Every claim about behaviour is checked against the code at the commit the PR is opened from (file and setting names cited where useful, as `path:line` is not stable, cite the file and the name).
- Untracked owner files stay untracked: `docs/diagrams/`, `docs/memos/`, `assets/`, `romans.py`. The pages may not link to them. (call) The builder doesn't use them as sources either: "coming next" and the designed memory come only from public material (GitHub issues #3 and #30, the ADRs, the committed plans and specs, bead `coolhunter-vision-yma` for the Shopify catalog). The memo holds private notes that must not reach a public page.
- GitHub issue numbers are verified with `gh` against `ernestomancebo/coolhunter` (the repo's GitHub name) before they are linked; on 2026-12-13: #3 one conversation per user, #12 this documentation, #30 the model-led memory store, #32 the Colorist routing investigation. An issue that can't be verified isn't linked.
- One PR, titled with the `docs:` prefix.

## Approaches

- **A. One page per area (chosen by the owner).** `README.md` plus `docs/product.md`, `docs/agent.md`, `docs/app.md`, `docs/experiments.md`. Cheapest to write and keep current; each area reads top to bottom. The Agent page will be long, so it opens with a table of contents.
- **B. A folder per area** with a README front door and several focused pages (for example `docs/agent/run-policies.md`). Each topic linkable on its own, but more files to keep in step. Not chosen.
- **C. A docs website** at coolhunter.app/docs. Search and a polished site, but a build and deploy pipeline to maintain, away from the code reviewers read. Not chosen; could later be built from A's pages.

## The pages

### `README.md`

In this order:

1. Title and one line: a personal shopper you chat with, which learns your sizes, budget and colours. A prominent link to https://www.coolhunter.app. The builder checks whether sign-up is still behind the Clerk waitlist and says so ("join the waitlist") if it is.
2. The problem it solves, in three or four sentences: finding clothes that fit, suit you and fit your budget means repeating the same facts to every shop and search; Coolhunter keeps those facts and its colour study and uses them for you.
3. How it works at a glance: one Mermaid diagram, browser → Next.js chat app (Clerk) → FastAPI shopper API (LangGraph) → Postgres (Neon), private Blob, AI Gateway models; Logfire alongside.
4. Explore: the four areas, one line each, linking `docs/product.md`, `docs/agent.md`, `docs/app.md`, `docs/experiments.md`.
5. Repository map: a short tree of top-level folders with one line each (`apps/web`, `packages/api`, `packages/core`, `src/coolhunter_vision`, `ml`, `scripts`, `docs`, the `*.just` files).
6. Reference: `GLOSSARY.md`, `docs/adr/README.md`, `CHANGELOG.md`, `packages/api/evals/README.md`.
7. Quick start for contributors: two or three lines that link to the run-locally section of `docs/app.md` (no setup text in the README).

Target: under about 100 lines.

### `docs/product.md`

- **What Coolhunter does today**, as a user sees it on coolhunter.app, grouped by capability:
  - Profile: tell it your measurements, clothing sizes, budget (with currency) and style preferences; it keeps them until you change or delete them, and shows them in the app.
  - Colour study: a selfie measured with computer vision, two questions (jewellery, sun), a played-back season and palette to confirm; the selfie is deleted as soon as it is measured.
  - Conversations: several conversations per user, listed in the app, deleted after 30 days idle.
  - Forget me: deletes everything after a confirmation.
  - Help.
  - What it answers with "coming soon" today: searching for clothes, picking and revising results, outfit photos.
  The builder derives this list from the code (the Router's intents, `choose_route`, the phrasebook's fixed lines and the web app), not from this spec, and adjusts it if the code differs.
- **Coming next**, each with a GitHub issue link where one exists:
  - Searching for clothes with your facts applied, on a structured catalog (the Shopify Global Catalog in place of Google Shopping).
  - One lasting conversation per user, with hunts (open items such as "a wedding guest dress for October") that the shopper keeps working on (#3, #30).
  - The model-led agent that leads with tools (see the Agent page).
  - Outfit photo matching from the vision work (see Experiments).
  - Later, and deferred: Keiki as a second channel, a gift advisor.
  (call) Items that exist only as beads are described without a link; beads are not public-facing.
- **Privacy in one paragraph**: what is kept and for how long (profile until deleted, conversations 30 days idle, selfie deleted after measuring), linking ADRs 0007, 0008, 0009.

### `docs/agent.md`

Opens with a table of contents and a one-paragraph summary that names the two agents: the live routed shopper, and the model-led agent that is designed and evaluated but not live. Sections:

1. **Architecture today (live).** The LangGraph graph of `entrypoints/shopper_graph.py` as a Mermaid diagram: listen → route → one of colorist, stylist, forget, help, coming_soon → respond. What each node does. The Router reading each message, the decision classifiers that run beside it (study answers, currency, "delete everything?"), and code gates checking facts. LangGraph as an adapter over use cases (ADR 0003).
2. **Run policies.** A table of the limits, each with its setting name and default as found in `platform/settings.py` at the time of writing: chat timeout, primary-model timeout before fallback, decision-model timeout and minimum confidence, maximum output tokens, maximum tool calls (and where it applies), monthly search cap, upload size and pixel limits, retention days. Plus the cost record per turn (`GatewayCostCallback`, the turn span's cost and `coolhunter.chat_models`). The builder includes only limits that exist in code and says which part of the system each one governs.
3. **Models, chosen by evals.** (call) The split: the live pair (`shopper_model` deepseek-v4.1-flash, `shopper_fallback_model` gpt-6-luna) and the conversation-suite scores that back it go here; the agent-suite baseline goes in section 6, as it measures the agent that isn't live. Which models run where (the shopper's chat model with its fallback; the decision models in order). How they were chosen: the three eval suites (intent, conversation, agent), what each measures, the baseline numbers and costs from `packages/api/evals/README.md` and ADR 0016, and the process: a suite run per candidate, results in Logfire, a decision recorded as an ADR. Links to the evals README for how to run them.
4. **Memory.** Live: the profile (kept until changed or deleted), the colour study state, the conversation history (30 days idle, purged daily). Designed: LangGraph `BaseStore` as long-term memory, a checkpointer, history compaction, hunts and episodes (#30, #3), labelled as not live.
5. **Human in the loop.** Where a person must confirm before anything happens: "forget me" (a code gate; anything but a clear yes deletes nothing), the colour study's played-back season (stored only after "yes"), a budget's currency, and in the model-led design a colour or budget clash raised once per piece with a per-piece "yes". Also what the agent never does without the person (deleting, storing a selfie).
6. **The model-led agent (designed, evaluated, not live).** A short section: its tools, its prompt layout (static rules, profile as memory, history, transient context), what the agent suite checks, and its open work (#30). Links the plan `docs/superpowers/plans/2026-12-13-agent-context-and-memory.md` and ADR 0016.

### `docs/app.md`

1. **How the app is assembled to serve the chat.** A Mermaid diagram of one chat turn: browser → Next.js route (Clerk session) → FastAPI `/v1/chat` (SSE) → LangGraph turn → Postgres / Blob / AI Gateway → streamed reply. The parts and their jobs: Next.js with assistant-ui, Clerk, the FastAPI shopper API in a container beside the database (ADR 0015), Neon Postgres, private Vercel Blob for selfies (ADR 0008), AI Gateway, Logfire, Vercel Cron for the daily purge. Links `apps/web/README.md` for the web app's routes and environment.
2. **Run it locally.** Moved from the README's "Develop in a container" and "Run the shopper locally" sections, unchanged in substance.
3. **Test.** `just test`, the suites, the Postgres tests, import-linter contracts. (call) A short section, from the Justfile and CI.
4. **Deploy and release.** (call) Moved whole from the README's "Deploying" section, the one-time setup included: it is already public, its values are placeholders, and the Verification rule forbids losing steps. Its content: the three kinds of deployment, releasing with release-please, images in Vercel Container Registry, start-up migration, by hand, one-time setup. Linked to ADRs 0012–0015.

### `docs/experiments.md`

The research behind the vision side, framed as experiments: question, setup, result, where the code and outputs are.

1. Overview: what the vision pipeline is for (street photo → garments → similar items) and how it relates to the shopper (not live; feeds "outfit photo matching" in Product).
2. Data: ModaNet annotations, PaperDoll photos, splits and grouping, the street held-out set, OCEANS street snaps (private evaluation only). Moved from the README's Milestone 0 and 1 and the OCEANS section, and from `docs/HANDOFF.md` section 4.
3. The segmenter: baseline, the model size and resolution screen, the full 960 px run, the final model and its scores. Moved from the README's Milestones 2 and 3, the screen and full-run sections, and `docs/HANDOFF.md` sections 2 and 5.
4. Training on Vast.ai: the launchers, budgets, recovery. Moved from the README's Vast.ai sections and `docs/HANDOFF.md` section 3.
5. Embedders and retrieval: links `ml/experiments/embedder_eval/README.md` and summarises its result.
6. Other research notes: `docs/imbalance-research.md`, `docs/keiki-setup.md`, linked with one line each.

Command blocks move with their text; nothing is lost from the README. (call) `docs/experiments.md` is the one home for the data, segmenter and street-set evaluation narrative; `ml/README.md` and the dataset cards keep only what describes their own folder and link here.

### `docs/adr/README.md`

A table of the 16 ADRs: number, title, one-line summary, and whether a later ADR amends or replaces it. Then two lines on when to write an ADR.

## What happens to the existing files

- `README.md`: rewritten as above; all its current sections move to `docs/app.md` or `docs/experiments.md`.
- `docs/HANDOFF.md`: (call) its sections 1–5 move into `docs/experiments.md`; section 6 (open work) is dropped, as open work lives in GitHub issues and beads. The file is deleted, and links to it (the README's first line, any others found by search) are updated.
- `ml/README.md`: stays as the folder's own card; gains a link to `docs/experiments.md`.
- `apps/web/README.md`, `packages/api/evals/README.md`, the dataset cards: stay; linked from the areas.
- `GLOSSARY.md`, `docs/adr/*`, `docs/superpowers/*`, `docs/agents/*`, `AGENTS.md`, `CHANGELOG.md`: unchanged, apart from broken links. (call) Links to `docs/HANDOFF.md` in the older plans (`2026-12-03-core-package.md`, `2026-12-05-api-packaging.md`, and any others a search finds) are repointed to `docs/experiments.md`.

## Verification

- Every relative link in the changed files resolves (a link check over the repo's markdown).
- Every Mermaid block renders on GitHub (check the PR's rendered view).
- Every setting name, default, model id and number in `docs/agent.md` matches the code and the evals README at the PR's commit.
- A search of the changed files finds no secrets, tokens, ids, slugs or email addresses.
- Nothing from the old README is lost: each of its sections has a new home.

## Left to the builder

- The exact wording, ordering inside a section, and the diagrams' layout.
- Which limits and numbers to include in the run-policies table, within the rule above.
- How much of the moved setup text to trim, as long as no command or required step is lost.
- The repository map's level of detail.
