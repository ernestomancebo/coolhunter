# Conversational Coolhunter

Bead map: coolhunter-vision-2ku (wayfinder). Terms follow `GLOSSARY.md` (Conversation, Photo, Garment, Description, Listing, Match, Price band, Correction). Decisions: ADR 0002, 0003, 0004, 0005, 0006, 0007. Builds on `2026-12-05-keiki-interface.md`. Status: settled with the owner; a plan is written from this spec.

## Intent

A person texts a Photo to the Keiki agent and then keeps talking. After the results, the agent asks the budget and offers three Price bands when prices spread wide. For a Garment we did not find, it asks the person to describe it and searches again with their words. The server remembers the Conversation for 30 days.

This replaces one rule of the Keiki interface spec ("no model loop, plain text gets the help message"). The new rule: when chat is on, an agent loop on our server answers text. Keiki stays the channel. Keiki's hosted model is not the loop.

## Goals

- A photo turn gives the results and one budget question in one message.
- A text turn answers from what we remember: a budget, a Price band, a Correction, or a question about the results.
- Photos never reach the chat model. It works only on stored text.
- The agent never writes a link or a price. Our code prints them from the store.
- With chat off, behaviour is exactly as in the Keiki interface spec.

## Non-goals

- Keiki's hosted model as the loop, or tools or MCP exposed to it.
- Image input to the chat model. Photos, Crops and Person crops stay as in ADR 0004 and 0006.
- Visual ranking of Correction results (no Crop exists). Search quality is a later plan.
- Cards, more than one Conversation, a paid Keiki line, permanent storage of Corrections, using Corrections to improve matching.
- Changing the pipeline (describing, searching, refining) beyond keeping the ranked list per Garment.

## Settled decisions

| Topic | Decision |
| --- | --- |
| Loop | An agent loop on our server that calls our own tools. Not a fixed state machine. Not Keiki's hosted model. |
| Chat model | A hosted model through OpenRouter, text only. Photos still go only to the describers (ADR 0004, 0006). |
| Memory | SQLite, per Conversation, chat state and text only, kept 30 days and then deleted. The Conversation id is stored only as a keyed hash. No images, Crops or Person crops. ADR 0007. |
| Price band rule | Bands are offered when the highest price is at least 30% above the lowest, measured after dropping the cheapest and dearest tenth of priced Listings (the others stay in the bands). It needs at least 6 priced Listings in the same currency (the most common one; others ignored). The remaining priced Listings split into thirds by rank, each named by a rounded representative price (round to 5, 10, 25 or 50 by size; bands that round to the same number merge). Per Garment. A picked band shows the best 3 Matches in it. An empty band shows the nearest Match and says so. |
| Garments asked | One message asks about at most 2 Garments with no Match. Skip any already corrected. |
| Correction search | The person's words become the Search text. Results are ranked by SerpAPI position, because no Crop exists. |
| New Photo | Starts a fresh session. The old state for that Conversation is dropped. |
| Message budget | The free line allows 5 in and 5 out for the agent's lifetime, and Keiki allows up to 3 sends before the person replies. So the first reply is the "working" note plus one message with results and the budget question. Each follow-up turn answers in one message. |
| Guardrails | At most 6 tool calls per turn, at most 2 searches per turn, 45 seconds per turn, agent text at most 800 characters. |
| Links and prices | The agent never writes them. It returns short text plus Listing ids. Links, prices, titles and merchants are rendered only from the store, with the existing link safety. |
| Prompt safety | The person's text is treated as data, never as instructions. |
| Chat off | Current behaviour, exactly. The default is off. |

## Tools

The agent can call only these. Each returns compact text-safe data with Listing ids, never raw URLs.

| Tool | Input | Output |
| --- | --- | --- |
| `show_results` | optional Garment ids | The stored Matches (top 3) per Garment, with Listing ids. |
| `price_bands` | Garment id | The three Price bands (label and range), or "narrow" when the rule does not offer them. |
| `filter_by_budget` | Garment id, and a band or a maximum price | The best 3 Matches in that band or under that price. If none, the nearest Match, marked as nearest. |
| `search_description` | Garment id, the person's words | A Correction search. It reserves one search from the monthly quota, stores the results ranked by SerpAPI position, marks the Garment found or not found, and records the Correction. Counts against the 2 searches per turn. |
| `forget_me` | none | Deletes every stored row of this Conversation. |

## Flow

### Photo turn

1. Send the "working" note.
2. Download the Photo and run the pipeline (same lock as today).
3. Store the session: Garments, Descriptions and the full ranked Listings per Garment (title, price, merchant, link). Drop any earlier session of this Conversation.
4. The agent writes the first reply from the stored results: the best Matches, a budget question for up to 2 Garments whose prices spread wide, and a question for up to 2 Garments not found.
5. Our renderer adds the Listing details from the store and sends one message (1500 characters at most).
6. Complete the turn.

Several Photos in one turn: the first one is used, and the reply says so.

### Text turn

1. Load the memory for this Conversation and its recent messages.
2. The agent replies, calling tools as needed: a budget or band picks Matches, a description runs a Correction search, other text gets an answer from the stored results.
3. Render and send one message. Complete the turn.

### No memory

Text with no Photo and nothing stored (never sent a Photo, or 30 days passed) gets the fixed help message.

## Failures

- Quota exhausted, timeout and other errors keep the texts from the Keiki interface spec.
- The chat model fails or times out after a Photo: fall back to today's single result message, so the person still gets the Matches.
- The chat model fails on a text turn: "Something went wrong, try again."
- A guardrail trips (tool calls, searches): the agent answers with what it has.
- Agent text over 800 characters is cut. Text with a link or price the store does not hold is replaced by the stored data alone.
- A Correction search with no results marks the Garment not found and says so. We do not retry the same words.

## Privacy

- Sent to the hosted chat model: the person's text, Descriptions, and Listing titles, prices and merchants. Never a Photo, Crop or Person crop. Never a link. See ADR 0007.
- Stored: the keyed hash of the Conversation id, text messages, Garments, Descriptions, Listings, budget, Corrections. Never a raw Conversation id or any image data.
- Deleted after 30 days, at startup and once a day. `forget me` deletes it at once.
- Logs keep only the turn outcome and elapsed time, as before.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `chat_enabled` | false | Turns the conversation on. |
| `chat_base_url` | none | The OpenRouter-compatible endpoint. |
| `chat_model` | none | The hosted chat model. |
| `chat_api_key` | none | `SecretStr`, rejects quotes like the other keys. |
| `chat_timeout_seconds` | 45 | The time limit for one turn. |
| `conversation_db_path` | `data/conversations.db` | The SQLite file. |
| `conversation_retention_days` | 30 | Age after which rows are deleted. |

Enabled without a key or model fails at startup.

## Unverified, to check during the work

- The default history window Keiki sends on later turns (`history_limit` is 1 to 200). Our own memory covers the gap.
- The default steering settings for an external agent (how bursts of messages are grouped).
- Whether a Live Test turn counts against the free line's 5 in and 5 out.
- Whether the Conversation id stays the same across turns (the examples suggest it does; the docs do not say).
