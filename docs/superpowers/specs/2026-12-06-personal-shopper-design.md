# Personal shopper: profile, facts check and routed agents

Status: design, agreed with the owner in conversation on 2026-12-05/06. Builds on `2026-12-05-conversational-coolhunter.md` (the chat agent, tools and 30-day conversation memory). Terms follow `GLOSSARY.md`. Related beads: `coolhunter-vision-yma` (structured catalog, now a prerequisite), `coolhunter-vision-aue` (gift advisor, deferred).

Marked "(call)" = decided by the assistant, not the owner; the owner can overturn any of them.

## Intent

Coolhunter stops being "send a photo, get matches" and becomes the owner's personal shopper. It knows the owner: sizes and measurements, budget, seasonal colour palette, and whether they usually want the exact item or the same style. It uses those facts on every search and keeps them current. Each message is understood first, the facts are checked in code, then a small specialised agent does the work.

Why: today's single agent searches with whatever it has, the results ignore size, budget and what suits the owner, and rules like "use the right facts" cannot be trusted to a small local model's prompt.

## Goals

- A profile ("facts memory") separate from the 30-day conversation memory, kept until the owner changes or deletes it.
- Searches use the profile's facts; the reply states which facts were used so the owner can correct them; missing or stale facts are asked for.
- Seasonal colour analysis of the owner from a selfie, measured with computer vision, confirmed by the owner, stored as season and palette.
- The palette is a preference: palette colours rank first for searches started from words; for a photo, the photographed colour wins and the shopper looks for the shade of that colour that suits the owner best, and says why.
- A LangGraph routing graph: a Router agent understands each message, code checks the facts, then a top-level agent (Finder, Stylist, Refiner) runs, using subagents (Matcher, Colorist) for specialised work.
- A local Streamlit chat page as the development channel; Keiki later as a second front end on the same shopper.

## Non-goals

- Other users, accounts, onboarding: only the owner. Bead 423 untouched.
- Gifts and profiles of other people: deferred to `coolhunter-vision-aue`.
- Image search (Google Lens, catalog image input) and hosting the Streamlit page beyond 127.0.0.1.
- Keiki message-budget tuning: Keiki is re-enabled later and adapted then.

## Anti-goals (a failure even if it works)

- Storing the selfie or any photo; sending the selfie or person crops to a hosted model.
- Hiding a result only because its colour is outside the palette.
- Guessing which garments the owner wants: with several garments and nothing specified, the Finder asks before searching.
- Silently using a stale or wrong fact: every result message names the facts it used.

## Constraints

- Search backend: the Shopify Global Catalog (`coolhunter-vision-yma` must land first: key, adapter, size / colour / gender / price filters, 24 h detail and 10 min price caching limits, no standing product database: store product ids and refetch for display).
- Models: chat and understanding on local Ollama `llama3.2` by default, OpenRouter by settings. The profile (sizes, measurements, season, budget) may go to the hosted chat model: it is tied only to the hashed conversation key (owner decision; the new ADR records it and amends ADR 0007's list). The selfie and person crops never leave the machine (ADR 0006).
- Crops expire after 15 minutes; local visual matching against thumbnails is not part of this design (call: the catalog's filters replace it).
- Clean architecture and the 7 import-linter contracts: facts check and routing rules are application code; LangGraph, MediaPipe and LLM adapters are outer layers (ADR 0003 puts the graph in entrypoints).

## Approaches considered

- A. Router plus specialised agents: one model call picks the intent, then an agent per intent. Short prompts, but mixed messages ("size M and under 80") can be misrouted, and fact rules live in each agent's prompt.
- **B. Understand, then a facts check in code, then the agents (owner's choice).** One model call extracts the intent and any facts the message states; plain code checks the profile; then an agent runs. Fact rules are guaranteed by code; mixed messages work because facts are extracted in the same call. Cost: a new kind of request needs code.
- C. One agent with more tools: cheapest, relies on a 3B model obeying the prompt.

Colour analysis, also considered:
- A vision language model reading the selfie: rejected; it names colours roughly and does not correct for lighting.
- **MediaPipe segmentation and measurement plus rules (owner's choice)**, below.

## Design (decided)

### Two memories

- Conversation memory: as today (`ConversationStore`, 30 days, HMAC key, photo session, Listings as catalog product ids, messages, corrections, budget).
- Profile (new port and SQLite adapter, same HMAC key, no expiry): sizes per garment class as the owner states them, optional measurements, budget preference (max price or "middle band", with currency), match preference (exact | style), colour season, sub-season and palette colour names. Each fact records when it was last confirmed.
- "forget me" deletes both memories; "forget my sizes" (or palette, budget) deletes one fact.

### Router (agent routing architecture)

The entry point is a Router agent (a LangGraph supervisor node): one model call per message with structured output: intent, any facts stated in the message (sizes, budget, colour, exact or style), the garments the owner names ("the jacket", "1 and 3"), and a free-text query when present. It routes to one top-level agent. Intents: `find` (a photo to shop from, or search from words), `pick` (which garments of a photo: "the jacket", "1 and 3"), `refine` (budget band, max price, "show more"), `correction` (describes a garment that was not found), `profile` (states or changes a fact), `colour_analysis`, `forget`, `help`.

Photos (call): a photo is a selfie only when the shopper is waiting for one (a pending "awaiting selfie" state set by the Stylist); otherwise it is an outfit photo and routes to the Finder.

### Facts check (code)

- Each search uses: the garment class's size, the budget, the match preference, the palette when present. Facts stated in the message apply to this search and are offered for saving.
- Missing fact that the backend can use: ask for it in one line before searching. Missing palette never blocks.
- Stale fact (call: older than its staleness window, set by the builder): search anyway, and ask in the result message whether it still holds.
- Every result message ends with the facts it used: "Searched as size M, under $80, same style. Change any of that?"

### Agents

Top-level agents (the Router picks one) and their subagents:

- Finder: every search. For a photo it calls the Matcher subagent to gather all the pieces, then:
  - one garment detected, or the owner named which ones (in the caption or a later `pick`): searches those, as many as named, within the quota;
  - more than one garment and nothing specified: asks what the owner wants from the image, listing the garments numbered by person, and searches on the reply.
  It also searches from words and runs `correction` searches. Uses the catalog's size, colour, gender and price filters; "exact" adds brand and model words from the description, "style" uses category, colour and fit (call). Palette colours rank first for word searches; for a photographed colour outside the palette it also searches the best-suiting shade of that colour and notes why.
  - Matcher (subagent of the Finder): extracts context from an image only, never searches. Decomposes every visible garment by person (today's detection, person describer and Descriptions) and returns them to the Finder; the result is stored in conversation memory so a later `pick` does not re-run it.
- Stylist: profile changes, and the colour study through its subagent:
  - Colorist (subagent of the Stylist): runs the colour study end to end (selfie, MediaPipe measurement, rules, follow-up questions, playback) and returns the confirmed season and palette to the Stylist, which saves them.
- Refiner: today's chat tools over the stored Listings (budget bands, max price, show more).
- Forget and help: code, no model.

Budget (call): results within budget rank first; over-budget ones show only as "nearest" when nothing fits, like the bands today.

### Colour study (the Colorist)

1. The Colorist asks for one daylight selfie, no filter, ideally no makeup, holding a sheet of white paper in frame.
2. Local computer vision: MediaPipe selfie multiclass segmenter (hair, face skin) and face landmarker with iris landmarks (iris region). Both models run locally (Apache 2.0); downloading them needs the owner's go.
3. White balance from the paper (fallback: gray-world); sample each region, convert to CIELAB; measure skin undertone, lightness, chroma, and the contrast between skin, hair and eyes.
4. Plain rules map the measurements to one of 12 seasons (repeatable and testable). The local vision model is at most an optional second opinion.
5. Two or three questions back it up (gold or silver jewellery, tan or burn); the readout is kept in conversation memory between those turns, never the image.
6. Playback for confirmation ("Soft Autumn: olive, camel, rust, warm teal. Right?"). Only the confirmed season and palette are stored. New ADR: the selfie is processed only on this machine and never stored.

### Channels

- Streamlit (new, local only, 127.0.0.1): a chat page that sends text and photos to the shopper through the same entry point Keiki uses and shows replies with links. Development channel now.
- Keiki: the existing route keeps working; re-enabled as a front end on the shopper later. With chat off, today's behaviour is unchanged (call).

## Left to the builder

Prompts; staleness window per fact; profile schema; where the pending selfie state lives; season rule thresholds and the 12 palette tables; the Streamlit layout; mapping palette names to catalog colour filters and query words.
