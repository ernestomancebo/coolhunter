# Keiki as the agent interface

Bead map: coolhunter-vision-2b4 (wayfinder). Terms follow `GLOSSARY.md` (Conversation, Photo, Garment, Description, Listing, Match). Decisions: ADR 0002, 0003, 0004, 0005. Builds on `2026-12-04-api-design.md` (plans 2a and 2b). Status: settled with the owner; plan 2d implements it.

## Intent

A person texts a Photo to the Keiki agent. The agent answers in the same Conversation with the Garments found and the best Matches. Keiki owns the channel (iMessage, SMS and others), the Conversation history and delivery. Our service owns the pipeline. No model loop and no LLM sit between them: a Photo runs the existing pipeline, and plain text gets a fixed help message.

## Goals

- One new route in the existing API: `POST /keiki/turn`. Keiki posts each turn to it (the `external` harness, `push` mode).
- Reuse the pipeline unchanged: the same code path as `POST /v1/match` (upload normalisation, graph, quota, caches).
- Text replies in v1: a short "working" message, then one message with the Matches. Cards are a later step.
- Only the owner's own Conversation is answered.

## Non-goals

- A model loop, tools or MCP exposed to Keiki's hosted agent (ruled out: we run the work, Keiki is the channel).
- Cards (`render_cards` is an MCP tool; no link field; deferred), typing indicators, Ed25519 verification, a task queue, inbox mode (the later option for a laptop that sleeps), more than one Conversation, any exposure of `/v1/match` or the test page.
- Changing the pipeline, the quota or the privacy rules.

## Settled decisions

| Topic | Decision |
| --- | --- |
| Shape | A route in the existing FastAPI app, not a second process. A background task does the work after a `202`. |
| Mode | `push`. Keiki needs a public HTTPS address: a named Cloudflare tunnel whose ingress allows only the path `/keiki/turn`. |
| Verification | HMAC-SHA256 with the agent signing secret: `Keiki-Signature: t=<unix>,v1=<hex HMAC(secret, "<t>.<raw body>")>`, checked on the raw bytes before parsing, 5 minute window, constant-time compare. Header `Keiki-Turn-Token` is the bearer for the turn routes. Stdlib only. |
| Dedupe | Redis `SET NX` on the turn id with a 1 hour TTL; a repeat answers `202` and does nothing. |
| Allow-list | `COOLHUNTER_KEIKI_CONVERSATION_ID` (the Conversation id; for SMS and iMessage it is the contact's phone number or handle). Any other Conversation: `202`, no work, no reply, nothing logged that identifies it. `COOLHUNTER_KEIKI_PAIRING=true` prints the first Conversation id seen to stdout once, for setup only. |
| Hosts | The turn URL and the attachment URL must be `https` and their host must be in `keiki_hosts` (default `onkeiki.com`). Anything else: the turn is completed as failed without sending the bearer anywhere. |
| Attachment | Exactly one image (`image/jpeg`, `image/png`, `image/webp`, `image/heic`, `image/heif`; HEIC and HEIF are converted to metadata-free PNG locally like the others, and the whole photo still goes only to Keiki, ADR 0004 and 0005 unchanged), at most the upload limits (10 MiB, 40 MP), downloaded from the signed URL into memory, never to disk; a redirect off-host is refused. No attachment, several, or another type (including `image/heic-sequence` and `image/heif-sequence`): the fixed help message. |
| Pipeline | The shared function behind `POST /v1/match` (extracted in plan 2d), run under a lock so one Keiki turn runs at a time. |
| Reply | At most 2 messages per turn (Keiki allows 3 before the person answers): (1) "Working on it, this takes a minute or two."; (2) one text with, per Person, per Garment: class, Description, then the top 3 Matches as `title, price, merchant` and the link. At most 1500 characters per message; extra Matches are dropped, never split. The `notes[]` are summarised in one last line. Then `POST {turnUrl}/complete {"status":"completed"}`. |
| Failures | Quota exhausted (`503`): "The monthly search limit is reached." Timeout (8 minutes, under Keiki's 10): "That took too long, try again." Any other error: "Something went wrong, try again." The turn is completed (`failed` for timeout and error), once. Idempotency keys: `<turn id>:ack`, `<turn id>:result`. |
| Help message | One fixed text: what to send (one Photo of an outfit), and one line: "Keiki stores photos for up to 90 days and describes them with a third-party model" (ADR 0005). |
| Privacy | Nothing from the Photo, the Description, a Listing, the Conversation id, the turn token or the signing secret is logged. Log only the turn outcome slug and elapsed time. |
| Exposure | The tunnel guard: a request that carries a Cloudflare header (`Cf-Ray` or `Cf-Connecting-Ip`) for any path except `/keiki/turn` gets `404`, so `/v1/match`, `/` and `/healthz` stay local even if the tunnel is misconfigured. Bead 423 still gates any wider exposure. |
| Settings | `keiki_enabled` (false), `keiki_signing_secret` (`SecretStr`, rejects quotes like the other keys), `keiki_conversation_id`, `keiki_pairing` (false), `keiki_hosts` (`("onkeiki.com",)`), `keiki_turn_timeout_seconds` (480). With `keiki_enabled` false the route does not exist (`404`). Enabled without a secret fails at startup, like a missing SerpAPI key. |

## Flow

1. Keiki posts a signed `keiki.turn` JSON to `POST /keiki/turn` with `Keiki-Turn-Id`, `Keiki-Turn-Token` and `Keiki-Signature`.
2. The route reads the raw body (capped at 256 KiB), verifies the signature, parses the JSON, checks the turn and attachment hosts, dedupes, checks the allow-list.
3. It answers `202` and starts a background task (tracked, cancelled at shutdown).
4. The task sends the "working" message, downloads the Photo, runs the pipeline, formats the reply and sends it, then completes the turn.
5. Any failure completes the turn as `failed` after one short message.

The payload fields used (from Keiki's external-harness page): `turnId`, `agentId`, `conversationId`, `channel`, `heldBack`, `keiki.turnUrl`, `messages[].text`, `messages[].attachments[]` (`id`, `mimeType`, `size`, `url`, `expiresAt`). Turn routes: `POST {turnUrl}/messages` (`text`, `idempotencyKey`), `POST {turnUrl}/complete` (`status`, optional `error`), both with `Authorization: Bearer <Keiki-Turn-Token>`. Held-back turns (`heldBack: true`, Live Test) are processed like real ones; Keiki captures the replies instead of delivering them.

## Unverified, to check during the work

- The exact top-level field names and the `type` value of a push turn (the docs show the arrival event, not a full turn): the first Live Test through the tunnel records a hand-trimmed fixture (no photo, no URL tokens).
- Whether `conversationId` for a 1:1 iMessage is the phone number or a handle; whether the shared free line (5 in, 5 out) can serve a push agent created with `deploy_agent`.
- Message length limits, whether `/complete` needs a body beyond `status`, whether Keiki retries a turn when we answer `202` and later never complete.
- Whether a plain-text link renders as a link in iMessage.
- ADR 0005 open questions (media step opt-out, deletion, region, DPA): ticket "Ask Keiki support".

## Order of work

1. Plan 2d (`docs/superpowers/plans/2026-12-05-keiki-handler.md`): settings, verification, reply formatting, Keiki client, turn processor, route and guards, then the owner-run tunnel and smoke test.
2. Later, by owner decision: cards, inbox mode, a conversational model, more than one Conversation (after bead 423).
