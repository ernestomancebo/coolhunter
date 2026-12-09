# Personal shopper: profile, facts check and routed agents

Status: design, agreed with the owner in conversation on 2026-12-05/06; revised 2026-12-06 for hosting on Vercel, more than one user, and delivery in parts (plan: `docs/superpowers/plans/2026-12-06-personal-shopper-d1.md`); revised 2026-12-07 to match the D1 code and the glossary's agent names. Builds on `2026-12-05-conversational-coolhunter.md` (the chat agent, tools and 30-day conversation memory). Terms follow `GLOSSARY.md`. Related beads: `coolhunter-vision-yma` (structured catalog, a prerequisite for D2), `coolhunter-vision-aue` (gift advisor, deferred).

Marked "(call)" = decided by the assistant, not the owner; the owner can overturn any of them.

## Intent

Coolhunter stops being "send a photo, get matches" and becomes each user's personal shopper. It knows the user: sizes and measurements, budget, seasonal colour palette, and whether they usually want the exact item or the same style. It uses those facts on every search and keeps them current. Each message is understood first, the facts are checked in code, then a small specialised agent does the work.

Why: today's single agent searches with whatever it has, the results ignore size, budget and what suits the user, and rules like "use the right facts" cannot be trusted to a small model's prompt.

## Goals

- A profile ("facts memory") separate from the 30-day conversation memory, kept until the user changes or deletes it.
- Searches use the profile's facts; the reply states which facts were used so the user can correct them; missing or stale facts are asked for.
- A colour study of the user from a selfie, measured with computer vision, confirmed by the user, stored as season and palette.
- The palette is a preference: palette colours rank first for searches started from words; for a photo, the photographed colour wins and the shopper looks for the shade of that colour that suits the user best, and says why.
- A LangGraph routing graph: a Router agent understands each message, code checks the facts, then a top-level agent (Finder, Stylist, Reviser) runs, using subagents (Matcher, Colorist) for specialised work.
- A hosted chat app (assistant-ui) as the channel; Keiki later as a second front end on the same shopper.

## Non-goals

- Open sign-up: users get in through Clerk with a waitlist that the owner approves. Bead 423 untouched.
- Gifts and profiles of other people: deferred to `coolhunter-vision-aue`.
- Image search (Google Lens, catalog image input).
- Keiki message-budget tuning: Keiki is re-enabled later and adapted then.

## Anti-goals (a failure even if it works)

- Keeping the selfie past its analysis, or sending it to any model (ADR 0008).
- Keeping a photo, crop or boxed photo after its conversation is purged or the user says "forget me".
- Sending a person crop to a hosted model that keeps the data (only zero data retention, ADR 0010).
- Hiding a result only because its colour is outside the palette.
- Guessing which garments the user wants: with several garments and nothing specified, the Finder asks before searching.
- Silently using a stale or wrong fact: every result message names the facts it used.

## Constraints

- Hosting: Vercel. The API runs as a container on Vercel Container Runtime, the chat app as a Next.js service in the same project. Data lives in Neon Postgres; images in one private Vercel Blob store; models are reached through Vercel AI Gateway with zero data retention, using a small fast model whose id is a setting. The container scales to zero, so there is no timer inside it: a daily Vercel Cron job (call) calls the web app's `/api/cron/purge`, which forwards to the API's `POST /internal/purge`. The API sweeps selfies older than a day, purges conversations idle for 30 days (each conversation's files first, then its rows; a failure is left for the next run) and deletes colour studies abandoned as long.
- Users: Clerk with a waitlist; every row is keyed by an HMAC of the Clerk user id, so the database alone does not say whose a row is (ADR 0009).
- Search backend (D2): the Shopify Global Catalog (`coolhunter-vision-yma` must land first: key, adapter, size / colour / gender / price filters, 24 h detail and 10 min price caching limits, no standing product database: store product ids and refetch for display).
- Models: the profile (sizes, measurements, season, budget) may go to the hosted model, tied only to the anonymised key, never to a name, email or id (ADR 0009, which amends ADR 0007's list). The selfie never goes to any model (ADR 0008).
- Crops and boxed photos are kept in the private Blob for the life of the conversation and deleted when it is purged (30 days without activity) or at once on "forget me". Person crops may go to a hosted vision model through AI Gateway with zero data retention (ADR 0010, which supersedes ADR 0006). Local visual matching against thumbnails is not part of this design (call: the catalog's filters replace it).
- Clean architecture and the 7 import-linter contracts: facts check and routing rules are application code; LangGraph, MediaPipe, Postgres, Blob and model adapters are outer layers (ADR 0003 puts the graph in entrypoints).

## Approaches considered

- A. Router plus specialised agents: one model call picks the intent, then an agent per intent. Short prompts, but mixed messages ("size M and under 80") can be misrouted, and fact rules live in each agent's prompt.
- **B. Understand, then a facts check in code, then the agents (owner's choice).** One model call extracts the intent and any facts the message states; plain code checks the profile; then an agent runs. Fact rules are guaranteed by code; mixed messages work because facts are extracted in the same call. Cost: a new kind of request needs code.
- C. One agent with more tools: cheapest, relies on a small model obeying the prompt.

The colour study, also considered:
- A vision language model reading the selfie: rejected; it names colours roughly, does not correct for lighting, and the selfie would leave our container.
- **MediaPipe segmentation and measurement plus rules (owner's choice)**, below.

## Design (decided)

### Two memories

- Conversation memory: as today (30 days, HMAC key, photo session, Listings as catalog product ids, messages, corrections, budget), now in Postgres and keyed by the user's anonymised key.
- Profile (new port and Postgres adapter, same anonymised key, no expiry): sizes per garment class as the user states them, optional measurements, budget preference (max price or "middle band", with currency), match preference (exact | style), colour season, sub-season and palette colour names. Each fact records when it was last confirmed.
- "forget me" deletes the profile, the conversations, the colour study, the conversation files and the selfies. Wiping the account takes two steps (ADR 0011): when the Router reads a message as a request to forget everything about the user, the shopper asks first ("delete everything about you?") and deletes only when the intent classifier reads a clear yes in reply, in the same conversation and within 10 minutes of the question; any other answer leaves the account alone. "Forget my sizes" (or palette, budget), and also "forget everything about my budget", forgets one fact and needs no confirmation.

### Router (agent routing architecture)

The entry point is a Router agent (a LangGraph supervisor node): one model call per message with structured output: intent, any facts stated in the message (sizes, budget, colour, exact or style), the persons and garments the user names ("person 2", "the jacket", "1 and 3"), and a free-text query when present. It routes to one top-level agent. Intents: `find` (a photo to shop from, or search from words), `pick` (which persons or garments of a photo: "just the second one", "the jacket", "1 and 3"), `revise` (budget band, max price, "show more": a revision), `correction` (describes a garment that was not found), `profile` (states or changes a fact), `colour_study`, `forget`, `help`.

Photos (call): a photo is a selfie only when the shopper is waiting for one (a pending "awaiting selfie" state set by the Stylist); otherwise it is an outfit photo and routes to the Finder. In D1, with no Finder yet, a photo sent when no colour study awaits a selfie, or when the Router fails, is deleted unread at once.

Focus: the Router keeps a focus in conversation memory: the stored Matcher breakdown of the last photo, the persons and garments chosen so far, and a pending pick when the shopper has asked which ones. "From the four people, just the second one" narrows the stored breakdown without running the Matcher again. A revision searches again with the focus and the new filters.

### Facts check (code)

- Each search uses: the garment class's size, the budget, the match preference, the palette when present. Facts stated in the message apply to this search and are offered for saving.
- Missing fact that the backend can use: ask for it in one line before searching. Missing palette never blocks.
- Stale fact (call: older than its staleness window, set by the builder): search anyway, and ask in the result message whether it still holds.
- Every result message ends with the facts it used: "Searched as size M, under $80, same style. Change any of that?"
- Budget currency is never defaulted. A budget stated without one ("under 80") reuses the currency of an earlier budget, and the reply says so; with none to reuse, the budget waits and the user is asked "USD, CAD, EUR or another?". A bare "$" or "dollars" is asked again.

### Agents

Top-level agents (the Router picks one) and their subagents:

- Finder: every search. For a photo it calls the Matcher subagent to gather all the pieces, then:
  - one garment detected, or the user named which ones (in the caption or a later `pick`): searches those, as many as named, within the quota;
  - more than one garment and nothing specified: shows the boxed photo and asks what the user wants from it, listing the garments under each numbered person, and searches on the reply.
  It also searches from words and runs `correction` searches. Uses the catalog's size, colour, gender and price filters; "exact" adds brand and model words from the description, "style" uses category, colour and fit (call). Palette colours rank first for word searches; for a photographed colour outside the palette it also searches the best-suiting shade of that colour and notes why.
  - Matcher (subagent of the Finder): extracts context from an image only, never searches. Detects each person, draws their box on the photo numbered left to right (call) and stores that boxed photo in Blob to show the user, so the user and the agent mean the same person by "person 2". Then it breaks every visible garment down by person (today's detection, person describer and Descriptions) and returns them to the Finder; the result is stored in conversation memory as part of the focus, so a later `pick` does not re-run it.
- Stylist: keeps the profile (records, confirms and forgets facts), and the colour study through its subagent:
  - Colorist (subagent of the Stylist): runs the colour study end to end (selfie, MediaPipe measurement, rules, follow-up questions, playback) and returns the confirmed season and palette to the Stylist, which saves them. (In D1 the Router sends colour study messages to the Colorist directly.)
- Reviser: runs a revision: today's chat tools over the stored Listings (budget bands, max price, show more), searching again with the focus and filters.
- Forget and help: code. The Router reads the forget and help intents; whether a reply to "delete everything?" is a yes is read by the intent classifier on AI Gateway decision models (ADR 0011); what happens next is code.

Budget (call): results within budget rank first; over-budget ones show only as "nearest" when nothing fits, like the bands today.

### Colour study (the Colorist)

1. The Colorist asks for one daylight selfie, no filter, ideally no makeup, holding a sheet of white paper in frame.
2. The browser uploads the selfie straight to the private Blob store with a presigned one-time URL for `selfies/{clerk_user_id}/{uuid}` (put only, images up to 10 MB); it is read once by our container, analysed, and deleted at once; a daily sweep deletes any selfie older than a day as a safety net (ADR 0008). It is never sent to a model.
3. Computer vision on the container's CPU: MediaPipe selfie multiclass segmenter (hair, face skin) and face landmarker with iris landmarks (iris region). Both models are Apache 2.0 and are fetched into the image, pinned by checksum.
4. White balance from the paper (fallback: gray-world); sample each region, convert to CIELAB; measure skin undertone, lightness, chroma, and the contrast between skin, hair and eyes. When no hair shows (bald, a hat, covered), the hair colour is read from the eyebrows and the playback says so; the study fails only if neither shows.
5. Plain rules map the measurements to one of 12 seasons (repeatable and testable).
6. Two or three questions back it up (gold or silver jewellery, tan or burn); the readout numbers are kept between those turns, never the image.
7. Playback for confirmation ("Soft Autumn: olive, camel, rust, warm teal. Right?"). Only the confirmed season and palette are stored.

### Channels

- Chat app (new): assistant-ui in Next.js (`apps/web`), deployed on Vercel in the same project as the API, signed in through Clerk. The browser talks only to Next.js, which forwards the user's token to the API. The API streams replies as the Vercel AI SDK UI message stream (written by FastAPI), with custom data parts for the palette swatch, the boxed photo and product cards (call).
- Keiki: the existing route keeps working locally; re-enabled as a front end on the shopper later. With chat off, today's behaviour is unchanged (call).

## Deliverables

- D1: the Router, the Stylist and the Colorist, deployed on Vercel with the chat app, Clerk, Neon and Blob. Find, pick, revise and correction answer "coming soon". Keiki and the photo pipeline stay as they are, local only.
- D2 and later: the Matcher (boxed photo, focus), the Finder, the Reviser, and the Shopify catalog (`coolhunter-vision-yma`).

## Left to the builder

Prompts; staleness window per fact; profile schema; where the pending selfie state lives; season rule thresholds and the 12 palette tables; the chat app's layout; mapping palette names to catalog colour filters and query words.
