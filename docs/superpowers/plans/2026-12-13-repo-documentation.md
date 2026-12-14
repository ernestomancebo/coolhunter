# Repository documentation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the README into a short front page that leads to four area pages (Product, Agent, Full-stack app, Experiments), with an ADR index, so a visitor learns what Coolhunter is, that it is live at coolhunter.app, where everything is, and how the agent works.

**Architecture:** Plain markdown rendered by GitHub, one page per area under `docs/`, Mermaid for diagrams. Existing README sections and `docs/HANDOFF.md` move into the area pages; nothing is lost. A small check script proves links resolve, moved commands survive and no secrets appear.

**Tech Stack:** GitHub-flavoured markdown, Mermaid, Python 3 (standard library) for the check script, `gh` for issue verification.

**Spec:** `docs/superpowers/specs/2026-12-13-repo-documentation-design.md` (read it before any task: its "The pages" section is the content outline each task writes).

## Global Constraints

- Plain markdown rendered by GitHub; diagrams only as Mermaid fenced blocks (` ```mermaid `).
- Domain words with their `GLOSSARY.md` meaning (Router, Stylist, Colorist, profile, colour study, hunt, measurements, size).
- Plain, short sentences; no marketing language.
- Every claim about behaviour checked against the code at the current commit; cite file and name, not line numbers.
- Never link to or draw facts from `docs/diagrams/`, `docs/memos/`, `assets/`, `romans.py`; never stage them.
- Live vs designed: anything not running on coolhunter.app today is labelled "designed, not live" (or "coming next" on the Product page). The model-led agent, hunts, `BaseStore` memory, checkpointer and compaction are not live.
- No secrets, tokens, real team slugs, project ids or email addresses. Placeholders such as `<team-slug>`, `team_...`, `prj_...` are fine.
- Link a GitHub issue only after `gh issue view <n> -R ernestomancebo/coolhunter` confirms it. Known on 2026-12-13: #3, #12, #30, #32.
- Each fact has one home; other pages link to it.
- Commit messages plain, no attribution trailers. One branch, `docs/dossier`; one PR at the end titled `docs: organise the documentation as a dossier in four areas` (opened only when the owner asks).
- Live URL: `https://www.coolhunter.app`.

## Review Focus

1. A reader follows a relative link from a page in `docs/` and lands on a 404 (paths relative to `docs/`, not the root): the link check runs over every changed file.
2. A moved command block is silently dropped or altered while trimming the old README: the preservation check compares every fenced block of the old README.
3. A placeholder-looking value is actually real (a team slug or project id copied from `.env` or the Vercel dashboard): the secrets check greps for `team_[A-Za-z0-9]{6,}`, `prj_[A-Za-z0-9]{6,}`, `sk_`, `pk_live`, `@` emails.
4. A run-policies default drifts from `platform/settings.py`: Task 4's step compares each value it writes against the file.
5. A Mermaid block with a syntax error renders as raw text on GitHub: each Mermaid block is checked in GitHub's rendered view before the PR is marked ready (Task 7).

---

### Task 1: Branch and the check script

**Files:**
- Create: `/private/tmp/claude-501/s/264397671690/scratchpad/doccheck.py` (scratch, not committed)
- Commit: the spec and this plan

**Interfaces:**
- Produces: `python3 <scratchpad>/doccheck.py links FILE...`, `... blocks OLD_REF FILE...`, `... secrets FILE...`; each prints offending items one per line and exits 1 if any, else prints `ok` and exits 0.

- [ ] **Step 1:** `git switch -c docs/dossier` from an up-to-date `master` (`git pull --ff-only` first).
- [ ] **Step 2: Write `doccheck.py`** with three subcommands:
  - `links`: for each markdown file, every `[text](target)` whose target is not `http(s):`, `mailto:` or a bare `#anchor`; strip `#fragment`; resolve relative to the file's directory; report targets that don't exist.
  - `blocks OLD_REF`: read `git show OLD_REF:README.md`, extract every fenced code block's body; normalise whitespace (collapse runs, strip); report each body not found (normalised) in the concatenated given files.
  - `secrets`: report lines matching `team_[A-Za-z0-9]{6,}|prj_[A-Za-z0-9]{6,}|sk_(test|live)_[A-Za-z0-9]|pk_(test|live)_[A-Za-z0-9]{6,}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}` (allow `noreply@` nothing else).
- [ ] **Step 3: Check it catches failures.** Run `links` on a temp file containing `[x](nope.md)` → exit 1 listing `nope.md`; run `blocks master README.md` → `ok` (the README contains its own blocks); run `secrets` on a temp file with `prj_abcdefgh` → exit 1.

- [ ] **Step 4: Commit the spec and this plan** (the script stays uncommitted): `git add docs/superpowers/specs/2026-12-13-repo-documentation-design.md docs/superpowers/plans/2026-12-13-repo-documentation.md && git commit -m "Design and plan the documentation as a dossier in four areas"`.

### Task 2: `docs/experiments.md`, retire `docs/HANDOFF.md`

**Files:**
- Create: `docs/experiments.md`
- Delete: `docs/HANDOFF.md`
- Modify: `ml/README.md` (one link line), `docs/superpowers/plans/2026-12-03-core-package.md`, `docs/superpowers/plans/2026-12-05-api-packaging.md` (repoint `HANDOFF.md` links)

**Interfaces:**
- Produces: `docs/experiments.md` with headings `## Data`, `## The segmenter`, `## Training on Vast.ai`, `## Embedders and retrieval`, `## Other research notes` (the README and Product page link these anchors).

- [ ] **Step 1:** Write the page per the spec's `docs/experiments.md` outline. Move, from `master:README.md`, the sections Milestone 0, Milestone 1, Milestone 2, Milestone 3, Benchmark CUDA on Vast.ai, Screen model size and resolution, Full 960 px run on Vast.ai, OCEANS street snaps (with every command block), and `docs/HANDOFF.md` sections 1–5 (drop section 6). Frame each as question, setup, result, where the code and outputs live. Overview says it is not live and feeds "outfit photo matching" in Product.
- [ ] **Step 2:** In `ml/README.md` add one line linking `../docs/experiments.md` as the write-up of the research. Repoint links to `HANDOFF.md` in the two plans to `../../experiments.md`. Run `grep -rn "HANDOFF" --include='*.md' . | grep -v node_modules | grep -v .venv` → only README.md (fixed in Task 6) and this plan/spec remain.
- [ ] **Step 3:** `git rm docs/HANDOFF.md`.
- [ ] **Step 4: Verify.** `doccheck.py links docs/experiments.md ml/README.md docs/superpowers/plans/2026-12-03-core-package.md docs/superpowers/plans/2026-12-05-api-packaging.md` → `ok`; `doccheck.py secrets docs/experiments.md` → `ok`.
- [ ] **Step 5: Commit:** `git add docs/experiments.md ml/README.md docs/superpowers/plans/2026-12-03-core-package.md docs/superpowers/plans/2026-12-05-api-packaging.md && git commit -m "Move the vision research into docs/experiments.md"` (the `git rm` is already staged).

### Task 3: `docs/app.md`

**Files:**
- Create: `docs/app.md`

**Interfaces:**
- Produces: headings `## How the app serves the chat`, `## Run it locally`, `## Test`, `## Deploy and release`.

- [ ] **Step 1:** Write `## How the app serves the chat`: a Mermaid sequence or flowchart of one turn (browser → Next.js route with Clerk session → FastAPI `/v1/chat` SSE → LangGraph turn → Postgres / Blob / AI Gateway → streamed reply), then one short paragraph per part per the spec, linking ADRs 0008 and 0015 and `../apps/web/README.md`. Verify route names against `apps/web/README.md` and `packages/api/src/coolhunter_api/entrypoints/shopper_api.py`.
- [ ] **Step 2:** Move `## Develop in a container`, `## Run the shopper locally` (under `## Run it locally`) and `## Deploying` (under `## Deploy and release`, whole, one-time setup included) from `master:README.md`. Fix relative links for the new location (`packages/...` → `../packages/...`). Link ADRs 0012–0015.
- [ ] **Step 3:** Write `## Test`: `just test`, `just lint-imports`, the Postgres tests via `COOLHUNTER_TEST_DATABASE_URL`, the web app's checks, and that CI runs them (`.github/workflows/ci.yml`); evals link to `../packages/api/evals/README.md`. Take commands from `Justfile`, `api.just` and `ci.yml` only.
- [ ] **Step 4: Verify.** `doccheck.py links docs/app.md`, `doccheck.py secrets docs/app.md` → `ok`.
- [ ] **Step 5: Commit:** `git add docs/app.md && git commit -m "Describe how the app serves the chat, how to run, test and deploy it"`.

### Task 4: `docs/agent.md`

**Files:**
- Create: `docs/agent.md`

**Interfaces:**
- Produces: headings `## Architecture today`, `## Run policies`, `## Models, chosen by evals`, `## Memory`, `## Human in the loop`, `## The model-led agent (designed, not live)`; a table of contents at the top linking them.

- [ ] **Step 1: Architecture today.** Mermaid flowchart of `build_shopper_graph` in `packages/api/src/coolhunter_api/entrypoints/shopper_graph.py`: `listen → route → {colorist, stylist, forget, help, coming_soon} → respond`. One line per node. Describe `route`'s four parallel reads (Router intent, study classifier, currency confirmation, forget confirmation) and that `choose_route` decides in code. Mention the open investigation #32 in one line. Link ADRs 0003 and 0011.
- [ ] **Step 2: Run policies.** A table: setting name, default, what it governs. Read each from `packages/api/src/coolhunter_api/platform/settings.py` (at least `chat_timeout_seconds`, `shopper_primary_timeout_seconds`, `decision_timeout_seconds`, `decision_min_confidence`, `chat_max_tool_calls` with where it applies, `monthly_search_cap`, `upload_max_bytes`, `upload_max_pixels`, `conversation_retention_days`) and `MAX_TOKENS` from `infrastructure/gateway_llm.py`. Add the cost record: `GatewayCostCallback`, the turn span attributes (cost and `coolhunter.chat_models`). Then re-open `settings.py` and confirm each default in the table equals the file.
- [ ] **Step 3: Models, chosen by evals.** Live: `shopper_model`, `shopper_fallback_model`, `decision_models` (in order) with their defaults; conversation-suite results from ADR 0016 and `packages/api/evals/README.md`. The process: suites, Logfire experiments, decision recorded as an ADR. Agent-suite baseline is not here (Step 6).
- [ ] **Step 4: Memory and human in the loop.** Memory: live (profile, colour study state, conversation history with 30-day idle purge, `application/purge.py`), designed (`BaseStore`, checkpointer, compaction, hunts, episodes; #30, #3) labelled not live. Human in the loop: forget me (code gate, anything but a clear yes deletes nothing), colour study playback confirmed before storing, budget currency, and the designed per-piece clash "yes". Verify each against `shopper_graph.py`, `application/forget_me.py`, `application/colour_study.py`, `application/facts.py`.
- [ ] **Step 5: The model-led agent.** Tools, prompt layout, what the agent suite checks, its baseline (from `packages/api/evals/README.md`), open work #30; link `superpowers/plans/2026-12-13-agent-context-and-memory.md` and `adr/0016-...md`.
- [ ] **Step 6: Verify.** `doccheck.py links docs/agent.md`, `secrets` → `ok`; `gh issue view 3 30 32` (one call each) succeeds.
- [ ] **Step 7: Commit:** `git add docs/agent.md && git commit -m "Document the shopper agent: architecture, run policies, models, memory, human in the loop"`.

### Task 5: `docs/product.md` and `docs/adr/README.md`

**Files:**
- Create: `docs/product.md`, `docs/adr/README.md`

**Interfaces:**
- Consumes: `docs/agent.md#the-model-led-agent-designed-not-live`, `docs/experiments.md` anchors.

- [ ] **Step 1: Product today.** Derive the list from the code, not the spec: the Router's intent kinds and `choose_route` (`shopper_graph.py`), the fixed lines in the phrasebook (`application/phrasebook.py`, `phrasings.json`), and the web app's pages (`apps/web`). Group as profile, colour study, conversations, forget me, help, and what answers "coming soon". Check whether sign-up is behind the Clerk waitlist (`apps/web` sign-up/waitlist routes) and state it.
- [ ] **Step 2: Coming next and privacy.** Per the spec's list, linking #3 and #30 only after `gh issue view`; the Shopify catalog without a link. One privacy paragraph linking ADRs 0007, 0008, 0009.
- [ ] **Step 3: ADR index.** A table of the 16 ADRs: number (linked), title, one-line summary from each file's opening, and "amended by"/"replaced by" when an ADR says so (search each file for "amend", "supersede", "replace"). Two closing lines on when to write an ADR.
- [ ] **Step 4: Verify.** `doccheck.py links docs/product.md docs/adr/README.md`, `secrets` → `ok`.
- [ ] **Step 5: Commit:** `git add docs/product.md docs/adr/README.md && git commit -m "Add the product page and an index of the decisions"`.

### Task 6: The README

**Files:**
- Modify: `README.md` (rewrite)

**Interfaces:**
- Consumes: the four pages and `docs/adr/README.md`.

- [ ] **Step 1:** Rewrite per the spec's `README.md` outline, in order: title and one line with the `https://www.coolhunter.app` link (and waitlist note if Task 5 found one); the problem in 3–4 sentences; one Mermaid diagram (browser → Next.js/Clerk → FastAPI/LangGraph → Postgres (Neon), private Blob, AI Gateway; Logfire alongside); Explore (four links, one line each); repository map; Reference; contributor quick start linking `docs/app.md#run-it-locally`. No setup text.
- [ ] **Step 2: Verify.** `wc -l README.md` → under about 100. `doccheck.py links README.md` → `ok`. `doccheck.py blocks master docs/app.md docs/experiments.md` → `ok` (every old README command block survived). `doccheck.py secrets README.md` → `ok`.
- [ ] **Step 3: Commit:** `git add README.md && git commit -m "Rewrite the README as the front page of the dossier"`.

### Task 7: Whole-branch checks

- [ ] **Step 1:** `doccheck.py links README.md docs/*.md docs/adr/README.md ml/README.md` → `ok`; `doccheck.py secrets` over the same → `ok`; `doccheck.py blocks master docs/app.md docs/experiments.md` → `ok`.
- [ ] **Step 2:** `git status --short` shows only the owner's untracked files (`assets/`, `docs/diagrams/`, `docs/memos/`, `romans.py`) and nothing staged from them.
- [ ] **Step 3:** Read each page once as a visitor: live vs designed labels present on every not-live item; no fact repeated across pages without a link.
- [ ] **Step 4:** Report to the owner and ask before pushing `docs/dossier` and opening the PR. After the push, open each page on GitHub and confirm every Mermaid block renders as a diagram, not as text.
