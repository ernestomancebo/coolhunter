# Deliverable 1: Personal shopper chat service (Router, Stylist, Colorist) on Vercel

Terms follow `GLOSSARY.md`. Items marked *As built (2026-12-07)* record where the code ended up differing from this plan.

## Context
The personal shopper design (`docs/superpowers/specs/2026-12-06-personal-shopper-design.md`) is large, so we split it up. Deliverable 1 ships the first part:
- **Agents:** an intent Router, the Stylist (keeps the user profile; this plan first called it the Facts agent) and the Colorist (colour study), all behind LangGraph.
- **Backend:** packed in Docker and deployed to Vercel Container Runtime.
- **Front end:** an assistant-ui chat app.
- **Integrations:** Neon Postgres and Vercel Blob.
- **Auth:** Clerk, with a waitlist that decides who gets in.

Find, outfit and refine intents answer "coming soon". *As built (2026-12-07):* the intents are find, pick, revise and correction; an outfit photo is deleted unread at once. Keiki and the photo-matching pipeline stay as they are, local only.

Owner decisions (this session):
- **Users:** multi-user via Clerk. Every row is keyed by the Clerk user id. *As built (2026-12-07):* by an HMAC of it (ADR 0009).
- **Selfie:** goes through a private Blob for seconds. It is read, analysed, and deleted right away, with a 1-day TTL sweep as a safety net.
- **Front end:** in this repo at `apps/web`, one Vercel project with two services.
- **Model:** a small, fast model through AI Gateway. The model id is a setting.
- **Privacy:** the profile may go to the hosted model under an anonymised key. The selfie never goes to any model.

More decisions (latest round):
- **Streaming:** no `assistant-stream`. FastAPI writes the Vercel AI SDK UI message stream (SSE) by hand. assistant-ui uses its AI SDK runtime (`useChatRuntime`) pointed at our Next.js proxy.
- **Matcher crops:** stored in the private Blob for the life of the conversation. They are deleted when the conversation is purged (30 days without activity) or at once on "forget me".
- **Hosted vision:** once the Matcher arrives, person crops may go to a hosted vision model through AI Gateway with zero data retention. A new ADR supersedes ADR 0006. The selfie still never goes to any model.

## Spec drift: what the design doc says vs. what we agreed
`docs/superpowers/specs/2026-12-06-personal-shopper-design.md` is out of date. Task 1 rewrites these parts before any code:

| Topic | The doc says | Agreed since |
|---|---|---|
| Users | Owner only, no accounts (Non-goals) | Multi-user through Clerk with a waitlist; rows keyed by the Clerk user id |
| Channel | A local Streamlit page; Keiki later | assistant-ui (Next.js, `apps/web`) on Vercel; Keiki later |
| Hosting | Local machine, SQLite, Ollama `llama3.2` / OpenRouter | Vercel: Container Runtime for the API, Neon Postgres, Blob, AI Gateway with a small fast model and zero data retention, Cron |
| Selfie | Never stored, processed only "on this machine" | Passes through a private Blob for seconds, analysed in our container, deleted at once plus a 1-day sweep; never sent to a model |
| Crops | Expire after 15 min (Redis); never leave the machine | Kept in Blob for the life of the conversation; may go to a hosted vision model with zero data retention (supersedes ADR 0006) |
| Persons in a photo | "garments numbered by person" | YOLO person boxes drawn and numbered on the photo, left to right. The boxed image goes to Blob and is shown to the user, so the user and the agent refer to the same person ("person 2") |
| Narrowing | Not covered | The Router keeps a *focus* in conversation memory: the stored Matcher breakdown, the chosen persons and garments, and a pending pick. "From the four people, just the second one" narrows the stored breakdown without re-running the Matcher. A revision re-searches with the focus and filters |
| Streaming / UI protocol | Not covered | The AI SDK UI message stream from FastAPI; custom data parts for the palette swatch, the boxed photo and product cards |
| Delivery | One design | Split into deliverables. D1 = Router, Stylist, Colorist, deployed. D2+ = Matcher, Finder, Reviser and the Shopify catalog (`yma`) |
| Agent naming | Stylist does profile changes plus Colorist | Keep it. In D1 the "Facts agent" *is* the Stylist's profile role; name it once in `GLOSSARY.md`. *As built (2026-12-07):* the code says Stylist (`Stylist` port, `infrastructure/stylist.py`); "Facts agent" is retired |

## Architecture
```
browser ──Clerk session──▶ apps/web (Next.js + assistant-ui)
                              │ route handlers: auth() → getToken() → Bearer
                              ▼  (Vercel services binding API_URL)
                         api container (FastAPI, slim "shopper" app)
                              │ verifies Clerk JWT (JWKS) on every /v1 call
                              ├─ LangGraph: router → stylist | colorist | coming_soon | forget | help
                              ├─ Neon Postgres (profiles, conversations/messages, colour-study state)
                              ├─ Vercel Blob (private, selfies/{clerk_user_id}/…: read once, delete)
                              └─ AI Gateway (OpenAI-compatible, zero data retention) for Router/Stylist
```
- **Auth path:** the browser only talks to Next.js, so the Blob token and backend URL stay server-side and there is no CORS.
- **Backend checks:** the backend still verifies every token itself:
  - an RS256 signature;
  - `iss`;
  - `exp` / `nbf`;
  - `azp` against an allow-list. *As built (2026-12-07):* required: the API will not start without `COOLHUNTER_CLERK_AUTHORIZED_PARTIES`, and refuses a token whose `azp` is missing or not listed.
- **Row keys:** `user_key = HMAC(clerk_user_id, COOLHUNTER_USER_KEY_SECRET)`, reusing `application/conversation_key.py`. The model never sees any id.
- **State:** lives in Postgres. The graph has no checkpointer.
- **Streaming:** `entrypoints/ui_stream.py` (new) writes the AI SDK UI message stream as SSE:
  - the header `x-vercel-ai-ui-message-stream: v1`;
  - `start`, `text-start` / `text-delta` / `text-end`, `data-<name>` parts, `finish`, and a final `[DONE]`.

  Check the exact part names against the AI SDK stream-protocol docs when building it. The front end uses `useChatRuntime` with a transport to `/api/chat`.
- **Blob layout** (one private store):
  - `selfies/{clerk_user_id}/{uuid}`: deleted at once after analysis. The front end uploads here and can't compute the HMAC, so the prefix is the Clerk user id; the backend checks it against the token's owner and maps the owner to `user_key`.
  - `conversations/{user_key}/{conversation_id}/…`: for D2 crops and boxed photos; deleted with the conversation.

  D1 creates the prefix rules and the delete-with-conversation hook, so D2 only adds writers.
- **Injected names:** Blob is reached by OIDC, with the store id in `COOLHUNTER_BLOB_STORE_ID`. The Neon integration uses a custom prefix, so its URLs arrive as `COOLHUNTER_STORAGE_DATABASE_URL` and `COOLHUNTER_STORAGE_DATABASE_URL_UNPOOLED`.
- **Colour study:** runs only on the container's CPU:
  - MediaPipe selfie multiclass segmenter (hair, face skin) and face landmarker (iris points 468–477);
  - white balance from the white paper, falling back to gray-world;
  - CIELAB measurements;
  - table-driven rules to one of 12 seasons;
  - two questions (jewellery, tan);
  - *As built (2026-12-07):* when no hair shows, the hair colour is read from the eyebrows and the playback says so; the study fails only if neither shows;
  - playback and confirmation, then season and palette saved to the profile.

## Step −1: squash and branch (first action after approval)
1. Make a safety backup: `git branch backup/pre-squash-2026-12-06` at the current master tip (`bd6fef5`).
2. Squash all 100 unpushed commits (`origin/master` = `00a03e6`..`bd6fef5`) into one:
   - `git reset --soft origin/master`, then `git commit -m "Vercel Hackaton"`. The message is plain, with no attribution trailers.
   - Nothing is staged now, and the uncommitted `.DS_Store` and `romans.py` stay out of the commit.
   - Check: `git diff backup/pre-squash-2026-12-06 HEAD` is empty, and `git log origin/master..HEAD` shows one commit.
3. `git switch -c feat/personal-shopper-d1` from the new master.
4. Nothing is pushed. You push when ready.
5. Then dispatch one implementer subagent per task on `feat/personal-shopper-d1`, starting with Step 0 and Task 1. Each task gets a review before the next.

## Step 0: register in beads
- Create an epic: "Personal shopper Deliverable 1: Router, Facts and Colorist agents on Vercel (assistant-ui, Clerk, Neon, Blob)".
  - P2, label `ready-for-agent`.
  - Description: the Context section and Spec drift table from this plan, plus a pointer to the plan file in `docs/superpowers/plans/`.
- Create child tasks under it for Tasks 1–14 and the provisioning steps, with blocking edges in plan order.
- Link it with `relates-to` to:
  - `coolhunter-vision-2ku` (conversational Coolhunter, where the chat agent came from);
  - `coolhunter-vision-2b4` (Keiki, the later channel);
  - `coolhunter-vision-yma` (catalog, which D2 needs);
  - `coolhunter-vision-aue` (gifts).
- Copy this plan to `docs/superpowers/plans/2026-12-06-personal-shopper-d1.md` and commit it together with the spec update in Task 1.

## Task 0: blockers (owner)
- Key rotated. Downloads approved (2026-12-06).
- Still open: the parked `pyproject.toml` / `uv.lock` edits. If they're not committed by Task 2, I stack the dependency changes on top and commit only my own hunks, using `git add -p` with explicit pathspecs.
1. **Commit your parked edits first.** Your uncommitted `packages/api/pyproject.toml` and `uv.lock` changes (gunicorn, uvicorn-worker) are in my way, because new dependencies and import-linter rules go in those files. Please commit them, or tell me to stack on top of them. Your `Dockerfile`, `.dockerignore` and `test_deploy_files.py` stay untouched: D1 adds its own `packages/api/shopper.Dockerfile`.
2. **Dependency dry run (network, needs your go).** I'd run `uv add --package coolhunter-api` with:
   - `psycopg[binary]`, `alembic`, `pyjwt[crypto]`, `mediapipe`.
   - The Vercel Blob Python SDK, or plain httpx against the Blob API if it's missing or immature.

   The risk is MediaPipe's dependencies on Python 3.14:
   - Its own wheel is `py3-none-manylinux_2_28`, so it isn't tied to a Python version.
   - Its dependencies (jax, opencv-contrib, sounddevice, matplotlib) are where 3.14 could fail.
   - Fallback: `[tool.uv] override-dependencies` to drop what the Tasks vision API doesn't use, and `opencv-python-headless`.
   - Last resort: run the service on 3.13.
3. **Model downloads (needs your go).** The image build fetches `selfie_multiclass_256x256.tflite` and `face_landmarker.task`, pinned by sha256.
## Tasks (TDD, one test file each, plain commits on master with explicit pathspecs)
1. **Bring the spec up to date, plus ADRs** (docs only; you review them before Task 2).
   - Rewrite the spec sections listed in the "Spec drift" table, and add a "Deliverables" section (D1 scope, D2+ scope).
   - `docs/adr/0008-selfie-passes-through-private-blob.md`: the selfie is an exception to "photos never stored"; it's never sent to a model.
   - `docs/adr/0009-hosted-multi-user-shopper.md`: Clerk with a waitlist, Neon, AI Gateway with zero data retention, the profile going to the model under an anonymised key. It amends ADR 0007.
   - `docs/adr/0010-person-crops-in-blob-and-hosted-vision.md`: crops kept in Blob for the conversation's life and sent to a hosted vision model with zero data retention. It supersedes ADR 0006.
   - Add the new terms to `GLOSSARY.md`: Profile, Fact, Colour study, Season, Palette, Focus, Boxed photo.
2. **Settings** (`platform/settings.py`).
   - Fields: `database_url`, `database_url_unpooled`, `user_key_secret`, `clerk_issuer`, `clerk_jwks_url`, `clerk_authorized_parties`, `blob_read_write_token`, `gateway_base_url` (default `https://ai-gateway.vercel.sh/v1`), `gateway_api_key`, `shopper_model`, `cron_secret`.
   - Use `AliasChoices` for the names Vercel injects (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `BLOB_READ_WRITE_TOKEN`, `AI_GATEWAY_API_KEY`, `PORT`).
   - Add the new secrets to the `_key_is_clean` validator.
3. **Profile domain** (`domain/profile.py`).
   - Types: `Profile`, `SizeFact`, `Measurements`, `BudgetPreference`, `MatchPreference` (exact | style), `Season` (12 values), `PALETTES`.
   - Operations: set, confirm, forget one fact, and a staleness check.
4. **Colour domain** (`domain/colour.py`, pure Python).
   - `RegionSamples` → `white_balance` → `srgb_to_lab` → `measure` → `ColourReadout(undertone, lightness, chroma, contrast)` → `season_from(readout, answers)`.
   - Tests: one table row per season, a Lab reference value, and the gray-world fallback.
5. **Ports, use cases and fakes.**
   - `application/ports.py` gains `ProfileStore`, `ThreadStore`, `ColourStudyStore`, `SelfieInbox` (take, then delete), `FaceAnalyser`, `IntentReader`, `FactsAgent`. *As built (2026-12-07):* `ThreadStore` is `ConversationHistory` and `FactsAgent` is `Stylist`; the Postgres tables keep the names `threads` and `thread_messages`.
   - `application/facts.py`: applies stated facts and does set, confirm, forget and summary. *As built (2026-12-07):* a budget's currency is never defaulted: an earlier budget's currency is reused (and the reply says so); with none, the budget waits and the user is asked "USD, CAD, EUR or another?"; a bare "$" is asked again.
   - `application/colour_study.py`: a state machine `awaiting_selfie → q_jewellery → q_tan → playback → confirmed` that stores only the readout numbers.
   - In-memory fakes go in `coolhunter_api/testing.py`.
6. **Postgres adapters** (`infrastructure/pg_stores.py`).
   - SQLAlchemy async with psycopg; `postgresql.insert().on_conflict_do_update`; `timestamptz` columns.
   - `prepare_threshold=None`, because Neon's pooler is PgBouncer.
   - Migrations: Alembic in `packages/api/migrations/`, run by `entrypoints/migrate.py` under `pg_advisory_lock` against the unpooled URL.
   - Tests: a contract suite that runs against the fakes always, and against Postgres when `COOLHUNTER_TEST_DATABASE_URL` is set.
7. **MediaPipe adapter** (`infrastructure/mediapipe_face.py`).
   - Loads models lazily and runs in `asyncio.to_thread`.
   - Downscales to about 1024 px, erodes the masks, samples the iris ring, and finds the paper.
   - Raises `NoFaceFound` or `TooDark`.
   - Tests use synthetic numpy images, plus one opt-in test with your consented fixture.
8. **AI Gateway adapters.**
   - `infrastructure/gateway_intent.py`: `with_structured_output`.
   - `infrastructure/facts_agent.py` (*As built (2026-12-07):* `infrastructure/stylist.py`, `GatewayStylist`): reuses the guardrails from `infrastructure/chat_agent.py` (timeout, tool-call cap, URL/amount scrubbing, JSON repair), pulled into shared helpers.
   - Zero data retention is set per request. Check the exact field in the Gateway docs.
   - Tests use a fake chat model, as `test_chat_agent.py` already does.
9. **Blob and Clerk adapters.**
   - `infrastructure/blob_inbox.py`: only the `selfies/{sub}/` prefix, a size cap, and delete in `finally`.
   - `infrastructure/blob_store.py`: deletes everything under `conversations/{user_key}/{conversation_id}/`. It is called by conversation purge and by "forget me".
   - `infrastructure/clerk_auth.py`: a cached `PyJWKClient`.
   - Tests use a test RSA key and JWKS through `httpx.MockTransport`, covering expired, wrong issuer, wrong `azp` and bad signature tokens. A test fails if the delete is skipped.
10. **Shopper graph** (`entrypoints/shopper_graph.py`, per ADR 0003).
    - Routes: `router → {facts, colorist, coming_soon, forget, help}`. *As built (2026-12-07):* `facts` is `stylist`, and the `refine` intent is `revise`.
    - An image counts as a selfie only while the study is `awaiting_selfie`. *As built (2026-12-07):* any other image, or any image when the Router fails, is deleted unread at once.
    - Tests: every route; mixed messages ("size M, under 80"); "forget me" clears all three stores. *As built (2026-12-07):* "forget me" deletes the profile, conversations, colour study, conversation files and selfies; only a plain whole-account ask wipes the account, and "forget everything about my budget" forgets one fact.
11. **Slim HTTP app.**
    - New files: `entrypoints/shopper_api.py`, `entrypoints/shopper_main.py`, and a slim `ShopperContainer` in `container.py` with adapters in `infrastructure/container.py`, so the layers contract stays as it is. It never touches Redis, SerpAPI, YOLO or Keiki.
    - Routes: `POST /v1/chat` (streamed through `entrypoints/ui_stream.py`; tests parse the SSE parts), the conversation and message routes for assistant-ui history (their paths stay `/v1/threads…`, assistant-ui's word), `POST /internal/purge` (needs `CRON_SECRET`), and `GET /healthz`.
    - Reuse `uploads.decode_photo`.
    - Tests: ASGITransport with signed test JWTs; 401 without a token; nothing in the slim app resolves the Redis or finder providers.
12. **Image** (`packages/api/shopper.Dockerfile`).
    - Multi-stage uv build, models fetched by checksum, runs as non-root.
    - Starts with `migrate && exec uvicorn coolhunter_api.entrypoints.shopper_main:app --host 0.0.0.0 --port ${PORT}`.
    - Test: a local `docker build` and `run` (only `coolhunter-` names, port 8010), then hit `/healthz`.
13. **Front end** (`apps/web`).
    - Packages: Next.js, `@assistant-ui/react`, `@assistant-ui/react-ai-sdk`, `ai`, `@clerk/nextjs`, `@vercel/blob`.
    - `clerkMiddleware` protects everything except sign-in and the waitlist.
    - Proxies: `app/api/chat` (streaming) and `app/api/threads/**`.
    - `app/api/selfie`: `handleUpload` for private images, max 10 MB, path `selfies/{userId}/{uuid}`. A custom attachment adapter sends that pathname. *As built (2026-12-07):* `handleUpload` needs a read-write token and the store is OIDC-only, so the route uses `handleUploadPresigned` with an `issueSignedToken` scoped to `selfies/{clerk_user_id}/{uuid}`: put only, images up to 10 MB, valid about 5 minutes, `ttlDays: 1` (ADR 0008).
    - History: a remote thread list plus `ThreadHistoryAdapter` backed by our API.
    - Cron route `app/api/cron/sweep`: deletes selfie blobs older than a day and calls purge. *As built (2026-12-07):* the route is `app/api/cron/purge` and only forwards to the API's `POST /internal/purge`; the API sweeps day-old selfies, purges conversations idle 30 days (files first, then rows; a failure is retried next run) and deletes abandoned colour studies.
    - UI parts: a palette swatch data part and a profile summary card.
    - Tests: vitest for token forwarding and the adapter.
14. **`vercel.json`.**
    - Services: `web` (`apps/web`) and `api` (container, `packages/api/shopper.Dockerfile`).
    - A binding `API_URL`, a rewrite of `/(.*)` to `web`, and the daily sweep cron.

## Provisioning (outward-facing, so I confirm each step with you before doing it)
1. Create the Vercel project from the repo and link it.
2. Connect Neon through the Marketplace. Confirm the pooled and unpooled URLs are injected, and make a dev branch for tests.
3. Create a private Blob store and confirm `BLOB_READ_WRITE_TOKEN` is injected. *As built (2026-12-07):* the store is reached by OIDC with `COOLHUNTER_BLOB_STORE_ID`; no read-write token.
4. Add Clerk through the Marketplace. Turn on waitlist mode and restricted sign-up. Note the issuer and JWKS URL, and set the authorised parties to the app's domains.
5. Set up AI Gateway: an API key or OIDC, the model id, a budget, and a check that zero data retention is available for that provider.
6. Set the env vars, `COOLHUNTER_USER_KEY_SECRET`, `COOLHUNTER_CLERK_*`, `COOLHUNTER_SHOPPER_MODEL` and `CRON_SECRET`. Secrets are generated locally and never printed. *As built (2026-12-07):* the owner also sets `PORT=8000` (api), `CLERK_ENCRYPTION_KEY` (web) and `COOLHUNTER_CLERK_AUTHORIZED_PARTIES` (api, required). The canonical list is the "Deploying" section of `apps/web/README.md`.

Leave Vercel Authentication off on production, because Clerk handles who gets in. Previews can keep standard protection.

## Risks
- **MediaPipe on Python 3.14:** the Task 0 dry run, then overrides.
- **Container Runtime and services are beta:** keep the image runnable with plain `docker run`, and verify that the binding works early with a skeleton deploy after Task 11.
- **assistant-ui is still 0.x, and the AI SDK stream protocol is versioned:** pin versions, and add a contract test of the SSE parts against the pinned `ai` version.
- **Pooler and prepared statements:** psycopg with `prepare_threshold=None`, and migrations on the unpooled URL.
- **A selfie left in Blob:** delete in `finally`, the daily sweep, and a test.
- **Wrong season:** your playback and confirmation before anything is saved, and the rules are table-tested.

## Verification
1. Locally: `uv run pytest`, `uv run lint-imports`, and the contract suite against a local or Neon-branch Postgres.
2. Build the image and run it, then `curl :8010/healthz`.
3. With `vercel dev` running both services:
   - sign in as a waitlisted user;
   - say "size M, budget under 80", reload, and check that the history and profile are still there;
   - "find a jacket" gets "coming soon";
   - do a colour study: selfie with white paper, two questions, confirm; season and palette are in the profile;
   - check that `vercel blob list selfies/` is empty;
   - "forget me" removes every row, conversation file and selfie for that user;
   - a call to the API without a token gets 401.
4. Deploy a preview and repeat step 3. Then promote to production, with your go.
