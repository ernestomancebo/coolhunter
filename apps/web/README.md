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
   ├─ /api/threads[/{id}[/messages]] ─▶ /v1/threads…          (list, open, rename/archive, delete, history)
   ├─ /api/selfie ── presigned PUT URL for selfies/{userId}/{uuid} in the private Blob store
   └─ /api/cron/purge (Vercel Cron, Bearer CRON_SECRET) ─▶ POST ${API_URL}/internal/purge
```

Every proxied call carries `Authorization: Bearer <Clerk session token>` and, on
Vercel, the request's `x-vercel-oidc-token`. Without a session the routes answer
401 and never call the API.

## Environment

| Name | Where | What |
| --- | --- | --- |
| `NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY` | build + runtime | Clerk publishable key. Inlined into the client bundle at build time, so it must be set for the build that ships. |
| `COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY` | runtime | Clerk secret key, passed to `clerkMiddleware({ secretKey })`. |
| `CLERK_ENCRYPTION_KEY` | runtime | **Required** by Clerk whenever `secretKey` is passed to `clerkMiddleware` (it encrypts the key it hands to `auth()`). 32 random bytes as hex: `openssl rand -hex 32`. |
| `COOLHUNTER_BLOB_STORE_ID` | runtime | The private Blob store, reached by OIDC (`VERCEL_OIDC_TOKEN`, provided by Vercel). Passed as `storeId` to `issueSignedToken`. |
| `API_URL` | runtime | The shopper API (Vercel services binding). Defaults to `http://127.0.0.1:8010`. |
| `CRON_SECRET` | runtime | Vercel Cron's bearer. The API checks the same value on `/internal/purge`. Unset: the cron route answers 404. |
| `BLOB_WEBHOOK_PUBLIC_KEY` | optional | Not needed: the selfie route asks for no upload-completed callback and turns every callback away. |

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

`pnpm build` needs no secrets: every page is rendered on demand. Locally, put the
variables above in `.env.local` (git-ignored), or use `vercel env pull`.

## Pinned versions

Next.js 16.5.1, React 19.3.1, `@assistant-ui/react` 0.15.38, `@assistant-ui/ai-sdk`
0.0.20 (the AI SDK v7 integration), `ai` 7.1.1, `@ai-sdk/react` 4.0.196,
`assistant-stream` 0.3.59, `@clerk/nextjs` 7.12.2, `@vercel/blob` 2.9.0,
Tailwind CSS 4.3.5, TypeScript 6.0.3 (eslint-config-next 16.5.1 supports < 6.1),
vitest 5.1.2. The lockfile is `pnpm-lock.yaml`.
