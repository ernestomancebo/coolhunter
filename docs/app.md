# The full-stack app

The shopper is a web chat in front of a Python API. This page shows how one chat turn travels through them, how to run the app on your machine, how it is tested, and how it is deployed and released. For how the agent decides, see [agent.md](agent.md).

## How the app serves the chat

```mermaid
sequenceDiagram
    actor B as Browser
    participant W as Next.js route /api/chat
    participant A as FastAPI /v1/chat
    participant G as LangGraph turn
    participant P as Neon Postgres
    participant S as Private Blob
    participant M as AI Gateway
    B->>W: message (Clerk session)
    W->>W: check the session, else 401
    W->>A: POST /v1/chat with the Clerk token
    A->>G: run the turn
    G->>P: read and write the conversation
    G->>S: read the selfie once, then delete it
    G->>M: model calls
    G-->>A: reply parts
    A-->>W: SSE stream
    W-->>B: stream passed back unbuffered
```

The browser only talks to the web app. The Clerk session token, the backend URL and the Blob credentials stay on the server.

- **Web app.** Next.js (App Router) with assistant-ui, in `apps/web`. Its pages are `/` (the public landing page; a signed-in visitor is sent on to `/chat`), `/chat` (the chat, which needs a session), `/onboarding` and `/profile` (My Profile; both need a session, see [Onboarding and My Profile](#onboarding-and-my-profile)) and `/privacy` (public). Its API routes are `/api/chat`, `/api/conversations`, `/api/products`, `/api/fragrances`, `/api/profile`, `/api/selfie` and `/api/cron/purge`. `/api/products` requires sign-in and forwards only `ids` and `country`. `/api/fragrances` is the same kind of proxy and forwards only `ids`. Every call it proxies carries the Clerk session token, and without a session it answers 401 and never calls the API. Public paths, which need no session, are `/`, `/privacy`, `/sign-in`, `/sign-up`, `/waitlist`, `/.well-known/*` and `/api/cron/*` (`apps/web/lib/routes.ts`). The landing photos are WebP files in `apps/web/public/landing/`, credited on `/privacy`; `just shopper::landing-webp` rebuilds them from a folder of JPEG originals (default `.landing-originals`, not tracked) at 1920 px, quality 75, skipping files that are up to date (`--force`, `--src DIR` and `--quality N` are options). Routes and environment are in [apps/web/README.md](../apps/web/README.md).
- **Clerk.** Signs users in.
- **Shopper API.** FastAPI, in `packages/api`. `POST /v1/chat` runs one turn and streams the reply as server-sent events. `/v1/conversations` lists, opens, renames, archives and deletes conversations. `GET /v1/products?ids=<product_id>[:<variant_id>],…&country=XX` returns product cards for up to 24 ids, in request order; `variant_id` in the answer is the variant resolved. A bad request is 422, a busy catalog is 503 `catalog-busy`, and with `catalog_enabled` off the endpoint is 404. `GET /v1/fragrances?ids=<provider_id>,…` returns the details the fragrance panel shows for one to six ids (notes, at most five each; projection word; year; audience; one 10ml.com link) and needs a session; a bad id list is 422, and with `fragrance_tools_enabled` off it is 404. The details come through the 10ML adapter's per-process cache of up to five minutes and are never stored. `/v1/profile` reads and edits the profile, described below. It runs as a container beside the database, so a turn does not cross the internet to reach its data ([ADR 0015](adr/0015-api-runs-beside-the-database.md)).
- **The turn.** The LangGraph turn decides what the shopper says. How it does that is in [agent.md](agent.md).
- **Neon Postgres.** Stores the profiles, the colour studies and the conversations; what is kept and for how long is in [agent.md](agent.md#memory). Every row is stored under a key derived from the Clerk user id, and a user never sees another user's conversation.
- **Private Vercel Blob.** Holds selfies. The browser uploads straight to a presigned, one-path URL; the API reads the file once and deletes it, and a daily purge sweeps any left behind ([ADR 0008](adr/0008-selfie-passes-through-private-blob.md)).
- **AI Gateway.** The one door to the hosted models.
- **Shopify Global Catalog.** Searched by the finder and looked up for the cards over its MCP endpoint. Search words, filters and the country go there, never the user key, name or email ([ADR 0017](adr/0017-search-the-shopify-global-catalog-keep-ids-refetch-for-display.md)). The cards show the shop's own url under "Open in shop", untouched.
- **Catalog cache.** A Redis shared by the API containers, keys expiring after 5 minutes. The provider is Upstash for Redis, from the Vercel Marketplace: `coolhunter_prd` for production and `coolhunter_stg` for preview and staging, both in `pdx1` beside the API ([ADR 0015](adr/0015-api-runs-beside-the-database.md)) with eviction on, each setting `COOLHUNTER_CACHE_REDIS_URL`. It holds product details (title, price, image, seller, shop link) for those 5 minutes; keys carry the country and product id, and it never receives your account or what you typed. The privacy notice names it. With no Redis URL the API uses an in-process cache.
- **Logfire.** Receives the API's request spans.
- **Vercel Cron.** Calls `/api/cron/purge` daily at 04:00 (`vercel.json`); the web app forwards it to the API's `/internal/purge`, which needs `CRON_SECRET`.

`vercel.json` describes one Vercel project with two services. `web` is public; `api` is a container with no public route of its own. The live site is `https://www.coolhunter.app`.

## Onboarding and My Profile

The profile has two editors on one store: the chat and the app ([ADR 0018](adr/0018-profile-is-edited-in-the-app-and-the-chat.md)). The app edits it through `/v1/profile` (`entrypoints/profile_api.py`, `application/profile_settings.py`, `application/colour_study_actions.py`), with no model call. All routes need sign-in.

| Route | What it does |
| --- | --- |
| `GET /v1/profile` | The profile view: `gender`, `sizes` (class, notation, value), `colour` (season, palette, neutrals), the optional `personal_style` (the style quiz result), `country`, `currency`, `joined_at` and `onboarding` (`needed`, `onboarded`, `incomplete`, `signal`). A first read records `joined_at`. |
| `PATCH /v1/profile` | Sets any of `gender`, `sizes`, `clear_sizes` (classes to drop), `country`, `currency` and `onboarded` (`completed` or `skipped`; the first record wins). It returns the new view. A country, currency or size that is not valid is 422 `invalid-profile`. |
| `DELETE /v1/profile` | Forget me: the same deletion as a confirmed "forget me" in the chat (below). 204. |
| `GET /v1/profile/colour-study` | The study's state, for the readout and its playback. |
| `POST /v1/profile/colour-study` | Starts a study. |
| `POST /v1/profile/colour-study/selfie` | Measures the uploaded selfie by its Blob `pathname`. A photo that cannot be read answers its own problem (`too-dark`, `no-face-found`, `invalid-photo`, `photo-too-large`). |
| `POST /v1/profile/colour-study/answers` | The two answers, `jewellery` and `tan`. |
| `POST /v1/profile/colour-study/confirm` | "Yes, that's me": only now is the season written to the profile. |
| `DELETE /v1/profile/colour-study` | Discards the study; the saved season stays. 204. |
| `GET /v1/profile/style-quiz` | The quiz definition. |
| `POST /v1/profile/style-quiz/preview` | Scores the answers and returns the result, without saving. |
| `PUT /v1/profile/style-quiz` | Confirms the answers and stores the result as the optional `personal_style` fact. |
| `DELETE /v1/profile/style-quiz` | Clears the stored result. 204. |

An answer, or a confirm with no readout to confirm, is 409 `study-not-ready`. The readout stays in the study's own server record; the browser keeps only the screen it is on.

The web app proxies each route under `/api/profile` (`apps/web/app/api/profile`), with the Clerk token, as `/api/products` does; the style quiz is at `/api/profile/style-quiz` (GET, PUT, DELETE) and `/api/profile/style-quiz/preview` (POST), and its screen is `/profile/style-quiz`. The stored `personal_style` fact is removed by forget-me with the rest of the profile; ranking and recommendation do not read it yet, a later change will. To swap a placeholder quiz photo for a real one, edit `apps/web/lib/style-quiz-manifest.json` and add the file under `apps/web/public/style-quiz/`. The selfie goes to the private Blob through `/api/selfie`, as in the chat.

- **Onboarding** (`/onboarding`) has four steps: gender, sizes, colour and shopping (country). The API never marks a step done; `incomplete` is worked out from the facts: no gender, no size, no season, no country. `needed` is true only for a profile that is empty and has no onboarded record.
- **My Profile** (`/profile`) shows a row each for gender, sizes, colour (season, "Your colours" and "Your neutrals", with "Redo colour study"), My Style (the quiz result, with "Take the quiz" or "Retake the quiz" and "Clear my style") and country and currency, and a "Forget my profile" dialog. Each change is saved on its own, one at a time.
- **Redirects.** `/chat` and `/profile` send a user to `/onboarding` when the API says `needed` and there is no record (`lib/onboarding.ts`); with no profile read, the chat opens. `/onboarding` stays open for anyone without an onboarded record, so a reload mid-flow resumes, and sends everyone else to `/chat`.
- **The dashboard** is a sidebar with Chat and My Profile. My Profile carries a dot only when the user has onboarded and something is missing (`signal`), and its label names what, in the order gender, sizes, colour palette, country (`lib/dashboard.ts`). The dot goes when the missing facts are filled in, in the page or in the chat.
- **Known limitation.** The conversation list is on `/chat` only. A user who leaves onboarding after saving a fact has `needed` false and no record, so `/chat` does not send them back.

## Run it locally

### Develop in a container

`.devcontainer/` gives a Linux environment with the versions CI uses: Python 3.14 through uv 0.13.1, Node 24 with pnpm, just, and a throwaway Postgres. Open the repo in VS Code and choose **Reopen in Container**, or use any tool that reads `devcontainer.json`. The first start installs every dependency, including the CUDA build of PyTorch that Linux gets from the lock file, so give Docker about 15 GB of disk.

Inside the container, `just test` runs the whole suite, the Postgres tests included: `COOLHUNTER_TEST_DATABASE_URL` points at the `db` service. The Python environment and `apps/web/node_modules` live in Docker volumes, so they never mix with the ones on your Mac. Training stays on the host or on Vast.ai, since the container has no GPU.

### Run the shopper locally

One command runs the whole shopper on this machine: Postgres and Redis in Docker, the API on `http://127.0.0.1:8010` and the web app on `http://localhost:3000`. It uses development instances of Clerk, Vercel Blob and AI Gateway, never the production ones. You need Docker, uv, pnpm and just.

```sh
just shopper::secrets   # once: adds the generated secrets to .env
just shopper::up        # Postgres, Redis, migrations, models, then the API and the web app; Ctrl-C stops them
just shopper::purge     # in another terminal: run the daily purge now, through the web app's cron route
just shopper::down      # stop Postgres and Redis; Postgres data stays in the shopper-pg volume
```

`up` reads `.env` at the repo root for both the API and the web app, so `apps/web/.env.local` isn't needed. It stops and names any variable that's missing, without printing values. Put these in `.env`:

| Name | Where it comes from |
| --- | --- |
| `NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY` | A Clerk **development** instance: Dashboard, API keys (`pk_test_...`). The API derives the issuer from it |
| `COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY` | The same instance (`sk_test_...`) |
| `COOLHUNTER_BLOB_READ_WRITE_TOKEN` | A separate **development** Blob store (Vercel, Storage, create a private store, `.env.local` tab). OIDC only exists on Vercel, so local runs use this token, in the web app and the API |
| `AI_GATEWAY_API_KEY` | A development AI Gateway key (Vercel, AI Gateway, API keys), ideally with its own budget |
| `COOLHUNTER_USER_KEY_SECRET`, `CRON_SECRET`, `CLERK_ENCRYPTION_KEY`, `CLOSET_READ_SECRET` | Generated by `just shopper::secrets` (32 random bytes each) |
| `LOGFIRE_TOKEN` | Optional: a Logfire write token, so the API's request spans go there (service `coolhunter-shopper-api`). Without it, the API uses the git-ignored `.logfire/` file that `logfire init use` writes, if there is one; otherwise nothing is sent |
| `LOGFIRE_API_KEY` | Optional: a Logfire project API key with the `project:read_datasets` and `project:write_datasets` scopes, only for `just api evals-push`, which uploads the eval datasets ([evals/README](../packages/api/evals/README.md)) |

**Catalog search** is off unless you set `COOLHUNTER_CATALOG_ENABLED=true`. These settings belong to it:

| Name | What it does |
| --- | --- |
| `COOLHUNTER_CATALOG_ENABLED` | Turns search on (`catalog_enabled`, default off) |
| `COOLHUNTER_SHOPIFY_CATALOG_URL` | The catalog endpoint; default `https://catalog.shopify.com/api/ucp/mcp` |
| `COOLHUNTER_SHOPIFY_AGENT_PROFILE_URL` | The agent profile the catalog is told about; default `https://www.coolhunter.app/.well-known/ucp/profile.json`, which is not deployed yet. The file is `apps/web/public/.well-known/ucp/profile.json` |
| `COOLHUNTER_SHOPIFY_API_KEY`, `COOLHUNTER_SHOPIFY_CLIENT_SECRET` | Optional. With both set, a token is sent; without them no header is sent |
| `COOLHUNTER_CACHE_REDIS_URL` | The shared cache. Must start with `redis://` or `rediss://`; empty means the in-process cache |

`just shopper::up` starts a Redis from `compose.shopper.yaml` (persistence off, 64mb, allkeys-lru) and defaults `COOLHUNTER_CACHE_REDIS_URL` to `redis://127.0.0.1:6380/0`. `just shopper::smoke-catalog` checks the live catalog and prints counts only. The deployed Redis is Upstash, in `pdx1` near the API ([ADR 0017](adr/0017-search-the-shopify-global-catalog-keep-ids-refetch-for-display.md)).

The database URL (`127.0.0.1:5433`, user and password `coolhunter`) and `COOLHUNTER_CLERK_AUTHORIZED_PARTIES=http://localhost:3000` have local defaults in `shopper.just`; a value in `.env` overrides them. Changing `COOLHUNTER_USER_KEY_SECRET` orphans every local row.

The API reloads on changes under `packages/api/src` and `packages/core/src`; the web app uses Next.js hot reload. `purge` needs `up` running and prints the counts the API returns.

## Other entry point: the photo-matching API

`packages/api` holds a second, older app. The shopper is `entrypoints/shopper_main.py`, the only one `packages/api/shopper.Dockerfile` runs. The photo-matching API is `entrypoints/main.py`, which calls `create_app` in `entrypoints/api.py`. It is not deployed on coolhunter.app.

It takes a photo at `POST /v1/match`, cuts the garments out with the segmenter, has a vision model describe each one and searches SerpAPI shopping for them ([ADR 0002](adr/0002-describe-garments-and-search-shopping-instead-of-an-embedded-catalog.md)). With `chat_enabled` on it adds a tool-calling chat agent (`LangGraphChatAgent`), and with `keiki_enabled` on it adds the Keiki channel. Both are off by default.

Start it with `just api serve`, or `just api dev` for hot reload and a debugger. It needs the segmenter weights, Redis and `COOLHUNTER_SERPAPI_KEY`; it stops at start-up if any is missing. The shopper never reads that key. Some run-policy settings apply only to this API; [agent.md](agent.md#run-policies) marks them.


## Test

Run everything from the repo root with [just](https://just.systems).

```sh
just test            # pytest: the root tests and the core and api package tests
just lint-imports    # import-linter checks the api layer rules
```

The Postgres tests need a throwaway database. Set `COOLHUNTER_TEST_DATABASE_URL` to one; without it they skip. Inside the dev container it is already set.

For the web app, run these in `apps/web`:

```sh
pnpm test    # vitest
pnpm lint    # eslint and tsc --noEmit
```

CI (`.github/workflows/ci.yml`) runs pre-commit on every change. The test jobs run only when the change touches their part, chosen by the workflow's `changes` filter: the root tests, the core tests, the api tests with `lint-imports` and a Postgres service, and the web app's `pnpm lint` and `pnpm test`.

Evals of the agent and its decision models are separate and paid. See [packages/api/evals/README.md](../packages/api/evals/README.md).

## Deploy and release

Three kinds of deployment, all made by GitHub Actions with the Vercel CLI ([ADR 0014](adr/0014-staging-on-merge-production-on-release.md)). `vercel.json` turns off Vercel's own Git deployments, so nothing deploys from a merge by itself.

| Push | Vercel environment | Data stack | Workflow |
|---|---|---|---|
| A pull request with the `preview` label, not in draft | Preview | test | Preview: `preview` |
| Merge to master that changes something staging serves | `staging`, at `staging.coolhunter.app` | test | Deploy: `migrate-staging`, `staging` |
| Merge of the release pull request | Production, at `www.coolhunter.app` | production | Release: `migrate-production`, `production` |

The test stack is one Clerk development instance, one Neon branch and one Blob store, shared by previews and staging. Production has its own of each, and different `COOLHUNTER_USER_KEY_SECRET` and `CRON_SECRET` values.

**Releasing.** Pull request titles use a conventional prefix (`feat:`, `fix:`, `docs:`, `chore:` and so on); the `pr-title` check enforces it, and a squash merge keeps the title as the commit. After each merge to master, release-please keeps one release pull request open, with the next version and the CHANGELOG. It is made with the workflow's own token, so CI does not start: close and reopen it once. Merging it tags `vX.Y.Z`, migrates the production database and deploys production from that commit. Production is built again, not promoted from staging, because the Clerk publishable key is built into the web app. To force a version (below 1.0 a `feat:` bumps the minor, so a few UI features can propose 0.5.0 when a patch is wanted), end a pull request's description with a `Release-As: 0.4.1` line as its own last paragraph: the repository squash-merges with the description as the commit message, and release-please then proposes that version. Add required reviewers to the `production` GitHub environment to approve each release by hand. The Python package versions are not bumped (`uv.lock` pins them); the tag and `apps/web/package.json` carry the version.

**Previews and cost** ([ADR 0021](adr/0021-previews-on-request-images-from-master-only.md)). A preview is a full build of the web app and the API container, so it is made on request: add the `preview` label to a pull request that is not a draft, and each push to it redeploys until the label is removed; a newer push cancels one still building. Draft pull requests and forks get none. Staging skips a master commit that changes nothing it serves (docs, tests, CI) and the release-please commit, which production builds next.

**Images.** Every push to master that touches the image (`packages/`, `pyproject.toml`, `uv.lock`), and a manual run of Deploy, pushes `vcr.vercel.com/<team-slug>/<project>/shopper:<commit sha>` to Vercel Container Registry ([ADR 0013](adr/0013-shopper-images-pushed-to-vercel-container-registry.md)); a release also tags it `shopper:vX.Y.Z`. Vercel's deploys still build from `packages/api/shopper.Dockerfile`; the pushed images are the record of what ran, and migrations run from them. List them with `vercel vcr tag ls shopper`; the Hobby plan keeps at most 50 per repository, and `vercel vcr image delete shopper <image-id>` prunes.

**Start-up migration** ([ADR 0012](adr/0012-migrations-run-in-a-release-job.md)). The image migrates the database before it serves, which adds seconds to every cold start. Staging and production already migrate in CI before they deploy, so set `COOLHUNTER_MIGRATE_ON_START=false` in those two Vercel environments (not Preview, local or compose, which keep the default). A manual `vercel deploy` to either of them then needs the migration run first: the Deploy workflow on master for staging, or the Release workflow's migrate step for production.

**By hand.** Run the Preview workflow from the Actions tab on any branch for a preview, or the Deploy workflow (on master it also migrates and deploys staging, which is how a new test database gets its schema the first time; on another branch it only pushes the image), or deploy from this machine with `just shopper::deploy` (a preview) or `just shopper::deploy --prod`, which pushes `shopper:<commit sha>-manual-<UTC time>` from your checkout, uncommitted changes included, and then runs `vercel deploy`. `just shopper::push-image` pushes without deploying. Both need Docker and `vercel link`.

One-time setup:

1. Repository variables (Settings, Secrets and variables, Actions, Variables): `VERCEL_TEAM_ID` (`team_...`), `VERCEL_TEAM_SLUG` (the slug in the dashboard URL), `VERCEL_PROJECT_NAME` and `VERCEL_PROJECT_ID` (`prj_...`, from `vercel project inspect`). Repository secret `VERCEL_TOKEN` (a Vercel access token scoped to the team). In the `production` and `staging` environments' secrets, `COOLHUNTER_STORAGE_DATABASE_URL_UNPOOLED` of that environment's database.
2. A Vercel OIDC policy that lets this repository push:

   ```
   vercel oidc-policies create --app vercel-container-registry --name push-shopper \
     --issuer https://token.actions.githubusercontent.com \
     --claim aud=https://github.com/<owner> --claim repository=<owner>/<repo> \
     --access read-write --project <project>
   ```

3. A Vercel custom environment `staging` (`vercel environments add staging`) with the domain `staging.coolhunter.app`. Set the same test values for `staging` and Preview: the Neon `COOLHUNTER_STORAGE_*` variables of the test branch, `COOLHUNTER_BLOB_STORE_ID` and the Blob webhook key of the test store, the Clerk development `pk_test` and `sk_test` pair, `COOLHUNTER_CLERK_AUTHORIZED_PARTIES` (`https://staging.coolhunter.app,https://coolhunter-*-<team-slug>.vercel.app`; a `*` stands for part of one host label, so previews with generated names sign in), `COOLHUNTER_USER_KEY_SECRET`, `CRON_SECRET`, `LOGFIRE_TOKEN` and `PORT=8000`. Production keeps its own values.
4. A first release: tag the commit that production runs as `v0.1.0`, so the first release pull request lists only what comes after it.
