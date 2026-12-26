# Coolhunter shopper: the chat app

A Next.js (App Router) app with [assistant-ui](https://www.assistant-ui.com) for the
personal shopper (D1: Router, Facts, Colorist). It talks to the shopper API
(`packages/api`, `coolhunter_api.entrypoints.shopper_main`). The browser only ever
talks to this app: the Clerk session token, the backend URL and the Blob
credentials stay server-side.

```
browser ─Clerk session─▶ proxy.ts (clerkMiddleware)
   │                          │
   ├─ /api/chat ──────────────┼─▶ POST  ${API_URL}/v1/chat     (SSE, passed back unbuffered)
   ├─ /api/conversations[/{id}[/messages]] ─▶ /v1/conversations… (list, open, rename/archive, delete, history)
   ├─ /api/products?ids&country ─▶ GET ${API_URL}/v1/products (signed in; only ids and country forwarded)
   ├─ /api/profile[/colour-study[/selfie|answers|confirm]] ─▶ /v1/profile… (My Profile and onboarding: read, edit, forget, colour study)
   ├─ /api/selfie ── presigned PUT URL for selfies/{userId}/{uuid} in the private Blob store
   └─ /api/cron/purge (Vercel Cron, Bearer CRON_SECRET) ─▶ POST ${API_URL}/internal/purge
```

Every proxied call carries `Authorization: Bearer <Clerk session token>` and, on
Vercel, the request's `x-vercel-oidc-token`. Without a session the routes answer
401 and never call the API.

## Environment

| Name                                                          | Where           | What                                                                                                                                                                  |
| ------------------------------------------------------------- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY` | build + runtime | Clerk publishable key. Inlined into the client bundle at build time, so it must be set for the build that ships.                                                      |
| `COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY`                  | runtime         | Clerk secret key, passed to `clerkMiddleware({ secretKey })`.                                                                                                         |
| `CLERK_ENCRYPTION_KEY`                                        | runtime         | **Required** by Clerk whenever `secretKey` is passed to `clerkMiddleware` (it encrypts the key it hands to `auth()`). 32 random bytes as hex: `openssl rand -hex 32`. |
| `COOLHUNTER_BLOB_STORE_ID`                                    | runtime         | The private Blob store, reached by OIDC (`VERCEL_OIDC_TOKEN`, provided by Vercel). Passed as `storeId` to `issueSignedToken`.                                         |
| `COOLHUNTER_BLOB_READ_WRITE_TOKEN`                            | local only      | A development store's read-write token. When set, the selfie route signs with it in place of OIDC, which only exists on Vercel. Never set it on Vercel.               |
| `API_URL`                                                     | runtime         | The shopper API (Vercel services binding). Defaults to `http://127.0.0.1:8010`.                                                                                       |
| `CRON_SECRET`                                                 | runtime         | Vercel Cron's bearer. The API checks the same value on `/internal/purge`. Unset: the cron route answers 404.                                                          |
| `CLOSET_READ_SECRET`                                          | runtime         | The queue consumer's bearer for the API's `/internal/closet/read`. The API checks the same value; it must differ from `CRON_SECRET`.                                  |
| `BLOB_WEBHOOK_PUBLIC_KEY`                                     | optional        | Not needed: the selfie route asks for no upload-completed callback and turns every callback away.                                                                     |

Clerk's own default names (`CLERK_SECRET_KEY`, `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`)
and Blob's (`BLOB_STORE_ID`, `BLOB_READ_WRITE_TOKEN`) are not read.

Clerk dashboard: turn on waitlist mode (restricted sign-up). `/waitlist` hosts
Clerk's `<Waitlist />`; `/sign-in` and `/sign-up` host `<SignIn />` / `<SignUp />`.

## Selfies

The attachment adapter uploads at send time, straight from the browser, with
`uploadPresigned` to `selfies/{clerkUserId}/{uuid}` (private). `/api/selfie`
(`handleUploadPresigned`) checks the Clerk session and the pathname, then issues
a signed token scoped to that one pathname: `put` only, JPEG/PNG/WebP/HEIC/HEIF,
10 MB, valid 5 minutes (the URL 2 minutes), no overwrite, a 1-day Blob TTL. The
chat message carries only the pathname: a file part with `url` = pathname,
`mediaType`, and `providerMetadata.coolhunter.pathname`. The API reads it once
and deletes it; its daily purge sweeps any left behind.

`handleUpload` (client tokens) needs a long-lived read-write token; this store
uses OIDC, which is why the presigned flow is used.

## Develop

```sh
pnpm install
pnpm dev          # http://localhost:3000, with the API on :8010 (see packages/api)
pnpm test         # vitest
pnpm lint         # eslint + tsc --noEmit
pnpm build
```

`pnpm build` needs no secrets: every page is rendered on demand. To run the
whole shopper (Postgres, the API and this app) from the repo's root `.env`, use
`just shopper::up`; [Run the shopper locally](../../docs/app.md#run-the-shopper-locally)
lists the variables. `vercel env pull` brings nothing useful yet: the project's variables
target Preview and Production only, not Development (see [Deploying](#deploying)).

## Deploying

One Vercel project, two [services](https://vercel.com/docs/services) (beta),
described in `vercel.json` at the repo root:

| Service | Built from                                                                                                                                                                         | Public                                              |
| ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| `web`   | `apps/web`, Next.js, `pnpm install --frozen-lockfile` then `pnpm build`                                                                                                            | Yes: the only top-level rewrite, `/(.*)`, goes here |
| `api`   | `packages/api/shopper.Dockerfile` on the [Container Runtime](https://vercel.com/docs/functions/runtimes/container) (beta); service root `.`, so the repo root is the build context | No: no rewrite targets it                           |

- **`API_URL`** is a [service binding](https://vercel.com/docs/services/bindings)
  on `web`. Vercel generates it, per deployment (a preview's `web` reaches that
  preview's `api`); never set it yourself. The binding is the only way in: the
  `api` has no public route, and calls over it skip Deployment Protection and
  the firewall. The `api` still checks the Clerk JWT on every `/v1` call and
  `CRON_SECRET` on `/internal/purge`.
- **Cron**: `crons` runs `GET /api/cron/purge` daily at 04:00 UTC on the
  production deployment only, with `Authorization: Bearer $CRON_SECRET`. The
  path goes through the top-level rewrite to `web`, which forwards to the
  `api`'s `/internal/purge`. Hobby runs it once a day, somewhere in that hour.
  (Vercel calls Cron Jobs legacy and offers
  [Schedules](https://vercel.com/docs/schedules/migrate-from-cron-jobs) instead:
  `"schedules": {"purge": {"schedule": "0 4 * * *", "path": "/api/cron/purge", "requestMethod": "GET"}}`
  in place of `crons`, never both.)
- **Queue**: `services.web.functions` gives
  `app/api/queues/read-garment/route.ts` a `queue/v2beta` trigger on the
  `closet-read` topic. Vercel documents such a function as private, with Vercel
  Queues its only caller; the route is public to Clerk, so confirm on a preview
  that a public `POST` is refused. Each message is also signed with a key derived
  from `CLOSET_READ_SECRET`, and an unsigned one is dropped. Off Vercel it
  answers 404 and the photos are read right after they are queued.
- **Size**: Vercel Functions default to 2 GB / 1 vCPU (Hobby's maximum; Pro
  goes to 4 GB / 2 vCPU in the dashboard), enough for MediaPipe (~1 GB). Max
  duration defaults to 300 s, which covers a streamed chat turn. Nothing in
  `vercel.json` changes either. Request bodies are capped at 4.5 MB, which is
  why selfies go straight to Blob.
- **Port**: the Container Runtime sends traffic to port 80 unless `PORT` is
  set. The image runs as a non-root user and listens on `${PORT:-8000}`, so set
  `PORT=8000` (below).
- **`.dockerignore`**: BuildKit reads `packages/api/shopper.Dockerfile.dockerignore`
  beside the Dockerfile. Vercel's docs don't say whether its builder does; if
  not, the root `.dockerignore` applies, which also keeps secrets, data and
  weights out but sends a larger context.

### Environment, per service

Variables are set on the project and target **Preview and Production** (no
Development). The integrations use custom prefixes, so the names differ from
their defaults.

| Name                                                          | `web` | `api` | Comes from                                                                                                                                                                                                              |
| ------------------------------------------------------------- | :---: | :---: | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `API_URL`                                                     |  yes  |       | Generated by the services binding                                                                                                                                                                                       |
| `VERCEL_OIDC_TOKEN` / `x-vercel-oidc-token`                   |  yes  |  yes  | Vercel (system). `web` forwards the request's token to the `api`, which uses it for Blob and AI Gateway                                                                                                                 |
| `NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY` |  yes  |  yes  | Clerk Marketplace integration (prefix `COOLHUNTER_AUTHENTICATION_`). The `api` derives the issuer and JWKS URL from it                                                                                                  |
| `COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY`                  |  yes  |       | Clerk Marketplace integration                                                                                                                                                                                           |
| `CLERK_ENCRYPTION_KEY`                                        |  yes  |       | **Owner**: `openssl rand -hex 32`                                                                                                                                                                                       |
| `COOLHUNTER_CLERK_AUTHORIZED_PARTIES`                         |       |  yes  | **Owner**, required: the web origin(s), comma-separated, e.g. `https://<project>.vercel.app,https://<custom domain>`. The `api` refuses to start without it, and rejects any token whose `azp` is missing or not listed |
| `COOLHUNTER_BLOB_STORE_ID`                                    |  yes  |  yes  | Blob store connection (prefix `COOLHUNTER_`); reached by OIDC, no read-write token                                                                                                                                      |
| `COOLHUNTER_STORAGE_DATABASE_URL`                             |       |  yes  | Neon Marketplace integration (prefix `COOLHUNTER_STORAGE_`), pooled                                                                                                                                                     |
| `COOLHUNTER_STORAGE_DATABASE_URL_UNPOOLED`                    |       |  yes  | Neon Marketplace integration; migrations run on it at container start                                                                                                                                                   |
| `COOLHUNTER_USER_KEY_SECRET`                                  |       |  yes  | **Owner**: `openssl rand -hex 32`. Keys every row (HMAC of the Clerk user id); changing it orphans all data                                                                                                             |
| `CRON_SECRET`                                                 |  yes  |  yes  | **Owner**: `openssl rand -hex 32`. Vercel Cron sends it; `web` forwards it; the `api` checks it                                                                                                                         |
| `CLOSET_READ_SECRET`                                          |  yes  |  yes  | **Owner**: `openssl rand -hex 32`, not the cron's. The queue consumer on `web` sends it; the `api` checks it                                                                                                            |
| `PORT`                                                        |       |  yes  | **Owner**: `8000`. Next.js on Vercel ignores it                                                                                                                                                                         |
| `COOLHUNTER_SHOPPER_MODEL`                                    |       |  yes  | **Owner**, optional: an AI Gateway model id (default `openai/gpt-4.1-mini`)                                                                                                                                             |
| `AI_GATEWAY_API_KEY`                                          |       |  yes  | **Owner**, optional: only if OIDC isn't used for AI Gateway                                                                                                                                                             |
| `COOLHUNTER_LOG_LEVEL`                                        |       |  yes  | Optional, default `INFO`                                                                                                                                                                                                |

Generate secrets locally and paste them into the dashboard (or
`vercel env add NAME preview` / `production`) without echoing them.

### Owner's remaining steps

The Vercel project, Neon, the Blob store and Clerk are provisioned and their
variables injected. Left to do:

1. Project settings: Root Directory is the repo root, Framework Preset
   **Services** (if Vercel didn't pick it from `vercel.json`), Fluid compute on
   (the default; the Container Runtime needs it).
2. Set `COOLHUNTER_USER_KEY_SECRET`, `CRON_SECRET`, `CLERK_ENCRYPTION_KEY` and
   `PORT=8000` for Preview and Production.
3. AI Gateway: either rely on OIDC (nothing to set: the forwarded
   `x-vercel-oidc-token` authenticates the `api`'s calls) or create a key and
   set `AI_GATEWAY_API_KEY`. Set a budget, choose `COOLHUNTER_SHOPPER_MODEL`,
   and check that zero data retention is available for that model's provider.
4. Deployment Protection: turn **Vercel Authentication off for Production**
   (Clerk decides who gets in). Previews may keep standard protection.
5. Clerk dashboard: waitlist mode on (restricted sign-up).
6. Set `COOLHUNTER_CLERK_AUTHORIZED_PARTIES` to the web origin(s): the
   production domain(s), plus each preview origin you test from (Clerk's `azp`
   is the exact origin; a preview URL not listed gets 401 from the `api`).
7. Connect the Git repository to the project.
8. Push a branch for the first preview deployment, then run the checklist below.

### Verification

1. Locally: `uv run pytest`, `uv run lint-imports`, and the Postgres contract
   suite with `COOLHUNTER_TEST_DATABASE_URL` (local or a Neon branch).
2. Build the image and run it, then `curl :8010/healthz`.
3. With `vercel dev` running both services (it needs Docker for the `api`, and
   injects `API_URL`):
   - sign in as a waitlisted user;
   - say "size M, budget under 80", reload, and check that the history and
     profile are still there;
   - "find a jacket" gets "coming soon";
   - do a colour study: selfie with white paper, two questions, confirm;
     season and palette are in the profile;
   - check that `vercel blob list selfies/` is empty;
   - "forget me" removes every row for that user;
   - a call to the API without a token gets 401.
4. Deploy a preview and repeat step 3. Then promote to production, with the
   owner's go. After the first production deploy, check the cron under the
   project's Schedules page (Cron Jobs tab) and run it once.

## Third-party assets

- `public/flags/*.svg`: country flags from
  [circle-flags](https://github.com/HatScripts/circle-flags) 2.8.3 by HatScripts,
  MIT licence (copyright (c) 2026 HatScripts; the full text is
  `public/flags/LICENSE.md`). `node scripts/make-flags.mjs` copies the
  flags for the countries in `lib/countries.ts` from the pinned devDependency.
  They are served from this app so no visit reaches a flag CDN.
- `public/onboarding/faces/*.svg`: the gender cards' faces, from
  [Open Peeps](https://www.openpeeps.com/) by Pablo Stanley, CC0 1.0 (public
  domain), rendered with [DiceBear](https://www.dicebear.com/) (MIT, copyright
  (c) 2024 Florian Körner; the `@dicebear/core` 9.4.3 and
  `@dicebear/open-peeps` 9.4.3 devDependencies). Skin and clothing are
  recoloured to neutral greys; the linework and hair stay black.
  `node scripts/make-faces.mjs` regenerates them deterministically.
- `OuterIcon` in `components/profile/icons.tsx`: the `jacket-duotone` icon from
  [Lucide Extended](https://github.com/applifted/lucide-extended) by Applifted,
  ISC licence, inlined. The licence text and copyright lines are in
  `components/profile/LICENSE-lucide-extended.md`.
- The other garment icons come from [Phosphor Icons](https://phosphoricons.com/)
  via `@phosphor-icons/react` 2.1.10 (MIT, copyright (c) 2020 Phosphor Icons;
  text in `components/profile/LICENSE-phosphor-icons.md`), duotone weight.
- The style quiz's question art (questions 1 to 4) is Phosphor duotone, except the infinity icon,
  which comes from [Tabler Icons](https://tabler.io/icons) via `@tabler/icons-react` 3.58.0
  (MIT, copyright (c) 2020-2026 Paweł Kuna; text in
  `components/style-quiz/LICENSE-tabler-icons.md`), imported by name.

## Pinned versions

Next.js 16.5.1, React 19.3.1, `@assistant-ui/react` 0.15.38, `@assistant-ui/ai-sdk`
0.0.20 (the AI SDK v7 integration), `ai` 7.1.1, `@ai-sdk/react` 4.0.196,
`assistant-stream` 0.3.59, `@clerk/nextjs` 7.12.2, `@vercel/blob` 2.9.0,
Tailwind CSS 4.3.5, TypeScript 6.0.3 (eslint-config-next 16.5.1 supports < 6.1),
vitest 5.1.2. The lockfile is `pnpm-lock.yaml`.
