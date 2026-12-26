# The shopper agent

This page covers two agents. The **live shopper** is the one on [coolhunter.app](https://www.coolhunter.app) today. It is a routed LangGraph graph: code picks one step for each message, and the models only read messages and write short replies. It calls no tools. The **model-led agent** is designed and evaluated, but it is not live. In that design one model leads the conversation and uses tools. Everything on this page describes the live shopper, except the last section and any part marked "designed, not live".

For how a turn travels through the web app and the API, see [app.md](app.md). The words used here (Router, Stylist, Colorist, profile, fact, colour study, hunt) mean what [GLOSSARY.md](../GLOSSARY.md) says.

## Contents

- [Architecture today](#architecture-today)
- [Run policies](#run-policies)
- [Models, chosen by evals](#models-chosen-by-evals)
- [Memory](#memory)
- [Human in the loop](#human-in-the-loop)
- [The model-led agent (designed, not live)](#the-model-led-agent-designed-not-live)

## Architecture today

One chat turn is one run of the graph built by `build_shopper_graph` in `packages/api/src/coolhunter_api/entrypoints/shopper_graph.py`. `run_turn` runs it.

```mermaid
flowchart LR
    msg([user message]) --> listen
    listen --> route
    route -->|colour study, a study answer, or a selfie| colorist
    route -->|profile, or a currency answer| stylist
    route -->|forget| forget
    route -->|help| help
    route -->|find or revise, with catalog search on| finder
    route -->|pick, correction, outfit photo, or find or revise with catalog search off| coming_soon
    route -->|message not understood| respond
    colorist --> respond
    stylist --> respond
    forget --> respond
    finder --> respond
    help --> respond
    coming_soon --> respond
    respond --> reply([reply])
```

What each node does:

- **listen** loads the conversation history, the colour study and the profile, and stores the user's message. All four run at once. From them it takes the last assistant reply, the study step, whether a budget waits for its currency, and whether "delete everything?" waits for an answer. An unknown conversation stops the turn before any model call.
- **route** reads the message in four ways at once (see below), then picks the next node.
- **colorist** runs the colour study (`ColourStudyFlow` in `application/colour_study.py`): it starts one, measures a selfie, or acts on the answer the study read. It uses no chat model. The selfie is measured in the API with MediaPipe and deleted at once.
- **stylist** keeps the profile (`FactsTurn` in `application/facts.py`). The Stylist model reads the profile, the Router's reading and the message. It returns a short reply and the facts to set, confirm or forget. Code keeps only facts the message really states, removes links and amounts from the reply and caps its length (`infrastructure/stylist.py`).
- **forget** asks "delete everything?", or acts on the answer. A request to forget one fact goes to the stylist instead. See [Human in the loop](#human-in-the-loop).
- **finder** searches the Shopify Global Catalog (`FindProducts` in `application/find_products.py`), only while `catalog_enabled` is on. It reads the Router's search fields, applies the profile's size, budget and colours and the ships-to country, keeps 6 products and stores their ids. If there is no country it asks, each time, until one is saved. With no query, garment or colour to search for, it asks what the shopper is looking for; it never searches the typed message. The reply is a phrasebook line built in code. A "show more" reads the latest `data-products` part of the conversation and uses its cursor; after the last page it says that was everything without searching again. If the catalog is busy, finds nothing or fails, the shopper says so; none of these crashes the turn.
- **help** says what the shopper can do today.
- **coming_soon** answers picks and corrections, and searches and revisions while `catalog_enabled` is off: it says they arrive in the next update. It offers to save any facts the message stated. An outfit photo is deleted unread.
- **respond** stores the reply in the conversation, with the data parts the chat app draws (the study step, the palette, the profile summary, the search's product ids). After "forget me" has deleted everything, it stores nothing.

The four reads in **route**:

1. **The Router** (`GatewayIntentReader` in `infrastructure/gateway_intent.py`) reads the intent of every message. It is one structured-output call to the shopper's chat model. The model sees the message, the study step, whether an image came, and the last reply. It sees no profile and no id.
2. **The study classifier** (`ColourStudyFlow.classify`) runs only while the study has asked a question or waits for a selfie. It asks the decision models which answer the reply gives (for example gold, silver, cancel, help).
3. **The currency check** runs only while a budget waits for its currency, at most 24 hours after its amount was stated. A decision model says whether the reply names a currency.
4. **The forget check** runs only while "delete everything?" waits for its answer in this conversation. A decision model says whether the reply is a clear yes or a clear no.

The decision models are described in [ADR 0011](adr/0011-intent-decisions-on-gateway-decision-models.md). The models only read. The decision is plain code. First `route` checks two cases:

- An answer to "delete everything?" decides the turn.
- If the Router failed, the shopper says it did not understand. An image that came with the message is deleted unread.

Otherwise `choose_route` decides, in this order:

- An image goes to the colorist only while the study waits for a selfie. Any other image is an outfit photo and goes to coming_soon.
- A reply that names the missing currency goes to the stylist.
- While the study has asked a question, the study's label decides: "help" and "forget" go to their nodes, and any other label answers the study. With no label, the message is routed as the Router read it.
- While the study waits for a selfie, only "cancel" and "restart" go to the colorist.
- Otherwise the Router's intent decides: `colour_study` to the colorist, `profile` to the stylist, `forget`, `help`, `find` and `revise` to the finder while `catalog_enabled` is on, and `pick`, `correction` (and `find` and `revise` while it is off) to coming_soon.

Open investigation: during a colour study, an off-topic message may be routed to the Colorist ([#32](https://github.com/ernestomancebo/coolhunter/issues/32)).

Other things that hold for every turn:

- **No model tools.** No model calls a tool. The finder's catalog call is made by code. The model calls are the Router's reading (which also reads the search fields), the Stylist's reply and the decisions.
- **Fixed lines.** The shopper's fixed lines (help, coming soon, the study's questions, "delete everything?") are said through the `Phrasebook` (`application/phrasebook.py`). Other wordings are written offline with the shopper model, reviewed and checked in. Nothing is generated at runtime, and every wording must keep the line's key words.
- **LangGraph is an adapter.** Each node is a thin function that calls a use case. The use cases reach the nodes through the graph's runtime context (`ShopperDeps`), so one compiled graph serves every request. The `domain` and `application` layers never import LangGraph ([ADR 0003](adr/0003-langgraph-is-an-adapter-over-use-cases.md)).
- **No checkpointer.** The graph compiles without one. Everything that lasts lives in the stores (see [Memory](#memory)).

## Run policies

These limits are in code. Defaults are from `packages/api/src/coolhunter_api/platform/settings.py`; each setting can be changed with its `COOLHUNTER_` environment variable (for example `COOLHUNTER_CHAT_TIMEOUT_SECONDS`). The last rows are constants, not settings.

| Setting | Default | What it governs | Part of the system |
|---|---|---|---|
| `chat_timeout_seconds` | 45 | The deadline for one Router reading or one Stylist reply, and the fallback model's timeout | Live shopper: chat model (`GatewayChats`, `GatewayIntentReader`, `GatewayStylist`). Also the [older chat agent](app.md#other-entry-point-the-photo-matching-api) |
| `shopper_primary_timeout_seconds` | 15 | How long the primary chat model has before the call is made again on the fallback | Live shopper: chat model (`GatewayChats`) |
| `decision_timeout_seconds` | 3.0 | The deadline for each decision model, before the next one is tried | Live shopper: decisions (`GatewayIntentClassifier`) |
| `decision_min_confidence` | 0.6 | The lowest confidence at which a choice (such as a study answer) counts; below it, no answer is read | Live shopper: decisions (`GatewayIntentClassifier`) |
| `chat_max_tool_calls` | 6 | The most tool calls in one turn; extra calls get a refusal, then the model must answer | Only the [older photo-matching API](app.md#other-entry-point-the-photo-matching-api)'s chat agent (`LangGraphChatAgent` in `infrastructure/chat_agent.py`, used by `entrypoints/api.py` when chat is on). Not the live shopper, which calls no tools |
| `monthly_search_cap` | 250 | Shopping searches per month | [Older photo-matching API](app.md#other-entry-point-the-photo-matching-api) (`SearchListings`, `SearchBudget`, its chat tools). The live shopper's catalog search does not use it |
| `upload_max_bytes` | 10 MiB (10 × 1024 × 1024 bytes) | The largest upload | Live shopper: the selfie inbox (`BlobSelfieInbox`). Also the older API's photos |
| `upload_max_pixels` | 40,000,000 | The largest image, in pixels | Live shopper: the selfie measurement (`MediaPipeFaceAnalyser`). Also the older API's photos |
| `conversation_retention_days` | 30 | How long an idle conversation or colour study is kept | Live shopper: the daily purge (`PurgeExpired`). Also the older API's chat store |
| `MAX_TOKENS` (constant, `infrastructure/gateway_llm.py`) | 600 | The most output tokens of one chat model call | Live shopper: chat model (`GatewayChats`) |
| `YES_ABOVE` / `NO_BELOW` (constants, `infrastructure/gateway_decisions.py`) | 0.8 / 0.2 | A yes/no answer counts as yes at 0.8 or more, as no at 0.2 or less, and as unsure in between | Live shopper: decisions |
| `FORGET_ANSWER_WINDOW` (constant, `domain/profile.py`) | 10 minutes | How long "delete everything?" waits for its answer | Live shopper: forget me |
| `SELFIE_MAX_AGE` (constant, `application/purge.py`) | 1 day | When an upload that no turn took is swept | Live shopper: the daily purge |
| `catalog_enabled` | off | Whether `find` and `revise` go to the finder | Live shopper: the finder |
| `fragrance_tools_enabled` | off | Whether the model-led shopper (with `agent_enabled`) gets its fragrance tools, `find_fragrances` and `inspect_fragrances` over the 10ML MCP and `save_scents`, and a compact fragrance summary in its memory. One flag for every fragrance tool; it stays off and is switched on separately | Model-led shopper (`ShopperTools`, `FragranceAdvisor`) |
| Catalog call (constants) | 1 per turn, 8 s, no retry | One Shopify call per turn, with a search limit of 24, 6 shown and at most 24 ids per `/v1/products` request. The one exception: a "show more" whose cursor Shopify rejects is searched once more without it | Live shopper: the finder (`ShopifyCatalog`) |
| Catalog cache (constants) | 300 s | How long product details are cached, in the shared Redis (`COOLHUNTER_CACHE_REDIS_URL`) or, with none set, in the process | Live shopper: the cards |

**The fragrance tools.** With `fragrance_tools_enabled`, the model-led shopper can call `find_fragrances` (recommend, search, similar, alternatives) and `inspect_fragrances` (look up and compare up to four fragrances, by name or by an earlier result's id), both through `FragranceAdvisor` and both inside the turn's cap of 4 tool calls. Together they make at most 3 calls to 10ML per turn; past that a tool answers `budget_spent` without calling 10ML. Their prompt rules (`application/agent_prompt_fragrance.txt`) are appended only when the tools are on, so with the flag off the prompt and its version are unchanged. The model gets compact lines (id, name, house, concentration, family, up to five notes, projection word, the app's reasons), a status and a `say` line on how to present it, never a link, the provider's own text or a score. A request with nothing to go on comes back as `needs_question` with the one question to ask. Its memory gains a `fragrance` entry (liked and avoided notes, occasions, fragrance-free, source) from the quiz or else the stated scents, never the quiz answers or scores. See [ADR 0019](adr/0019-fragrance-quiz-uses-tenml-and-deterministic-ranking.md).

**The fragrance results part.** When a `find_fragrances` call returns picks, or `inspect_fragrances` compares two or three fragrances, the turn adds a `data-fragrances` part (`application/fragrance_part.py`, `v: 1`, kind `results` or `compare`) beside the reply, only while `fragrance_tools_enabled` is on. It stores provider ids, name, house, concentration, the app's own reasons and conflict strings, an item status, the taste terms used, three flags and a title built from enums. It never stores notes, links, `character`, `differences`, `closeness`, any provider text or the person's own words. A results part holds at most 6 items (no cursor, no paging); a compare at most 3. The web fetches the notes and the one 10ml.com link when the panel opens, from `GET /v1/fragrances` (see [app.md](app.md)), and builds the compare's text from the note sets. See [ADR 0019](adr/0019-fragrance-quiz-uses-tenml-and-deterministic-ranking.md).

**The fragrance cold start and saving stated scents.** A discovery request with no quiz, no stated scents and no notes gets at most two questions, scents first ("Which scents do you tend to love or avoid?"), then the occasion ("What is it for: everyday, work, an evening out?"), each word for word and one per turn. Which have been asked is kept per conversation in the agent's checkpoint, beside the pending garment search under its own key (`fragrance_pending`), so a question the person passes over is not asked again for that request; the next search runs with whatever was answered, or the request alone. It is cleared when a search brings results, dropped after the same 30 days as the pending garment search (at a turn and by the daily `expire_pending`), and only fragrance calls read or write it: a thread written before it loads as it is. `save_scents` saves the liked and avoided notes the person states about themselves, in one `ProfileStore.mutate`, to "Scents you like" in My Fragrance. It takes the evidence rule of the profile facts (a literal span of the latest message, at most 200 characters, naming each note), refuses anything for someone else or from a message that speaks of another person, and is refused while the fragrance quiz is on file (the notes then shape that one search, and the shopper points to My Fragrance). A note's class is the quiz term lists' when they know it, else the model's proposal from the 11 classes marked as a guess, else none. A refusal says why and which list positions, never the person's words, and the shopper says a scent was saved only from a result that says so. It counts against the turn's cap of four tool calls, not against the 10ML calls, and writes only to our own database.

**The catalog data rule.** The shopper keeps no Shopify product data at rest. A `data-products` part holds only the query, filters, cursor and `{product_id, variant_id}` ids. Product details live only in the cache, keys `catalog:{country}:{product_id}`, each written with a 300 s expiry. A cache failure reads as a miss, and the log carries only the exception type; a Redis that is down can add about 2 to 4 seconds per call, outside the 8-second catalog budget. Logfire spans carry counts, latency and an error code, never a title, price, URL or query. The reply never names a price, shop or item. See [ADR 0017](adr/0017-search-the-shopify-global-catalog-keep-ids-refetch-for-display.md).

The agent eval's tool loop has its own cap of 4 tool calls (`AgentPolicy.max_tool_calls` in `entrypoints/agent_eval.py`). It does not read `chat_max_tool_calls`.

**The cost of each turn.** `run_turn` opens one span per turn, named `invoke_agent coolhunter-shopper` (the OpenTelemetry GenAI name for an agent run). When the turn ends, failed turns included, it sets two attributes:

- `operation.cost`: what the turn's model calls cost on AI Gateway, summed (`infrastructure/turn_cost.py`). `GatewayCostCallback` adds the cost the Gateway reports with each chat completion. The decision models add theirs too; each decision call also has its own span, `decision <model>`, with a `decision.cost` attribute.
- `coolhunter.chat_models`: the chat models that answered, each once. A turn that lists the fallback model is a turn where the primary model failed or ran past 15 seconds.

## Models, chosen by evals

The live shopper uses two kinds of model, the chat and decision models below; the closet adds a garment reader. All are reached through Vercel AI Gateway. Every request asks for zero data retention.

| Role | Setting | Default | Used by |
|---|---|---|---|
| Chat model | `shopper_model` | `deepseek/deepseek-v4.1-flash` | The Router's reading and the Stylist's reply |
| Chat fallback | `shopper_fallback_model` | `openai/gpt-6-luna` | The same calls, when the chat model fails or passes 15 seconds. An empty value turns the fallback off |
| Decision models, in order | `decision_models` | `typesafe-ai/jev-1.14.0`, then `openai/gpt-6-luna-decisions` | The study classifier, the currency check, the forget check, and the Colorist's check that a person really asks to redo a saved study |
| Garment reader (closet, not live yet) | `closet_reader_model` | `openai/gpt-6-luna` | Names a cut-out garment's type, pattern, details and material from its grey picture. No fallback; `closet_reader_timeout_seconds` (20) is its deadline, and its calls are not traced |

The chat model runs at temperature 0, with the 600-token output cap. `GatewayChats` in `infrastructure/gateway_llm.py` builds it with LangChain's `with_fallbacks`. The decision models are tried in order by our own code in `infrastructure/gateway_decisions.py`, each with its 3-second deadline. If both fail, the reply counts as no answer: a pending "delete everything?" is dropped and deletes nothing, a study reply is routed as the Router read it, and a currency counts as not named.

**How a model is chosen.** The models are picked with eval suites in `packages/api/evals`:

- **intent** scores each decision model on labelled replies to the shopper's questions.
- **conversation** runs scripted conversations through the real shopper graph, with in-memory stores. Each scenario checks the end state with plain assertions; a judge model then grades the transcript.
- **agent** scores chat models on the model-led design. It is described in [the last section](#the-model-led-agent-designed-not-live).

The process is the same each time: run a suite once per candidate model, send each run to Logfire as an experiment so runs can be compared, and record the choice as an ADR. [ADR 0011](adr/0011-intent-decisions-on-gateway-decision-models.md) records the decision models. Its accuracy and latency figures are still to be filled from an intent-suite run. [ADR 0016](adr/0016-model-led-shopper-runs-on-deepseek-with-luna-as-fallback.md) records the chat model and its fallback. How to run the suites is in [the evals README](../packages/api/evals/README.md).

**The conversation suite behind the live pair** (from ADR 0016):

- Before the switch, the suite scored `openai/gpt-4.1-mini`, deepseek and luna on the live prompts. Every plain check passed on all three.
- Deepseek wrote the budget amount in every Stylist reply, against the prompt. The app's scrubber then left "a budget of up to." behind. The Stylist prompt now says how to mention a budget without the number.
- After that change, the new pair scored 97%, as gpt-4.1-mini did. A case took 3.5 s on average against 5.4 s, and cost $0.00086 against $0.00148.

## Memory

### Live

The live shopper keeps three things, in Postgres. Rows are stored under an HMAC of the Clerk user id, never the raw id ([ADR 0007](adr/0007-chat-text-goes-to-a-hosted-model-and-memory-is-kept-30-days.md), amended by [ADR 0009](adr/0009-hosted-multi-user-shopper.md)).

| What | Where | How long |
|---|---|---|
| The **profile**: gender, sizes (one per notation in a garment class), measurements, budget, exact item or same style, the season, the ships-to country (which never goes stale; only "forget my country" clears it) and the currency prices are shown in. It also notes a budget that waits for its currency (for 24 hours after its amount was stated; after that it counts as absent, the budget is asked for again, and the next save clears it), a pending "delete everything?", when the user joined (`joined_at`) and how they left onboarding (`onboarded`: `completed` or `skipped`, with a time). The last two are not facts | `Profile` in `domain/profile.py`, `SqlProfileStore` | Until the person changes or deletes it |
| The **colour study** in progress: the step, the answers and the measured numbers, never the photo | `ColourStudy` in `application/ports.py`, `SqlColourStudyStore` | Cleared when the season is confirmed or the study is cancelled; deleted after 30 days idle |
| The **conversations**: text messages and the data parts of each reply, including a search's ids but no product details | `SqlConversationHistory` | Deleted, with their files in Blob, after 30 days idle |

The daily purge (`PurgeExpired` in `application/purge.py`) deletes conversations and colour studies idle for longer than `conversation_retention_days`, and sweeps uploads older than a day that no turn took. Vercel Cron starts it once a day ([app.md](app.md)). A selfie is never kept: the colour study measures it and deletes it at once.

**The new facts.** The profile is also edited in the app, through `/v1/profile` ([app.md](app.md#onboarding-and-my-profile)), on the same store the chat writes ([ADR 0018](adr/0018-profile-is-edited-in-the-app-and-the-chat.md)).

- **Gender** is female, male or non-binary. The stylist saves it only when the message says the user's own gender (`says_own_gender` in `infrastructure/gateway_intent.py`), never for a gift or someone else. The finder filters a search to the Female or Male department with it; non-binary or none applies no filter, and a gender stated in the message overrides the profile's for that search (`profile_gender_filter` in `application/find_products.py`).
- **Currency** is an ISO 4217 code, the one the user wants prices in.
- **Sizes** carry a notation: letter, number, or waist and length. A new size in a notation replaces only that notation's size for the class; one in another notation is kept beside it.
- **The model-led tool `save_profile_fact`** (designed, not live) takes `gender` and `currency` like any other kind. Unlike the stylist, it has no code check that the message states the user's own gender; it relies on the tool's docstring ("only the person's own, never for a gift or someone else").

**What forget-me clears.** "Forget my gender", "forget my currency" and "forget my country" each clear that fact only. A message that names every kind of fact reads as "forget me", but country, gender and currency are left out of that list (`_FORGET_ALL_KINDS` in `entrypoints/shopper_graph.py`), so naming sizes, measurements, budget, match and colour is enough to ask "delete everything?". A confirmed yes, or `DELETE /v1/profile` from the app, runs the same `ForgetMe`, which deletes the whole profile row, so gender, currency, country, `joined_at` and `onboarded` all go and onboarding starts again.

The models see little of this. The Router sees the message, the study step and the last reply. The Stylist sees the profile as plain facts, without ids or dates. No model sees the whole conversation history.

### Designed, not live

The model-led agent has a fuller memory design, in the plan [2026-12-13-agent-context-and-memory](superpowers/plans/2026-12-13-agent-context-and-memory.md). None of it runs today.

- **Long-term memory in LangGraph's `BaseStore`**: the profile, and later episodes of past conversations, under the same keyed hash.
- **A checkpointer** for the conversation's working state.
- **History compaction** at 85% of the smallest model's context window.
- **Hunts**: what the person asked the shopper to find over time, each holding the per-piece "yes" to a clash.

The store, the checkpointer and compaction are tracked in [#30](https://github.com/ernestomancebo/coolhunter/issues/30). One lasting conversation per person, with episodic memory, is [#3](https://github.com/ernestomancebo/coolhunter/issues/3).

## Human in the loop

Some actions happen only after the person confirms them. These gates are code, not model instructions.

**Forget me.** Forgetting one fact ("forget my budget") goes to the Stylist and removes that fact only. "Forget me", or a message the Router reads as naming every kind of fact, first asks: "Delete everything: your profile, colour study, closet, conversations and photos? Yes or no." The profile notes when and in which conversation it asked (`ask_to_forget` in `domain/profile.py`).

- Only a clear yes deletes anything: a decision model must read yes at 0.8 or more, in the same conversation, within 10 minutes.
- A clear no answers "Nothing deleted".
- Anything else drops the request and deletes nothing: an unclear answer, a failed classifier, an image, an expired request or a message in another conversation. The message is then routed as the Router read it.
- On a yes, `ForgetMe` (`application/forget_me.py`) deletes the conversation files in Blob, the selfies, the conversations, the colour study and the profile. Every step runs even if an earlier one fails, and each can be retried.

**The colour study's season.** After the selfie and two questions, the study plays back a season and some of its colours. The season is saved to the profile only after the person says yes (`_confirm` in `application/colour_study.py`). A no or "not sure" offers to retake the selfie or adjust the answers. With a season already saved, a new study starts only on a clear request to redo it.

**A budget's currency.** A budget with no currency takes the currency of the budget already saved, and the reply says so. With no budget saved, nothing is guessed: the budget waits in the profile, and the shopper asks which currency. Only a reply that names one saves it. A bare "$" or "dollars" is asked again (`application/facts.py`).

**Facts in other messages.** Facts stated in a message that is not about the profile, such as a search, are only offered for saving.

**Photos.** An image is read only while the colour study waits for a selfie. Any other image is deleted unread ([ADR 0008](adr/0008-selfie-passes-through-private-blob.md)).

**Designed, not live: the per-piece "yes".** In the model-led design, when a garment's colour does not suit the person's season or its price is above their budget, the agent says so once for that piece and asks. A yes is recorded on a hunt for that piece only (`record_yes`). It is not a standing permission and is not saved as a preference.

## The model-led agent (designed, not live)

In this design one chat model leads the conversation. It decides each step, calls tools, reads their results and replies. It exists only as a draft prompt (`packages/api/evals/agent_prompt.txt`), a set of eval rows (`agent_turns.jsonl`) and the harness in `entrypoints/agent_eval.py`. Nothing of it touches the live shopper.

**Tools** (stubs in the eval; nothing is searched or saved): `save_profile_fact`, `run_study_step`, `add_hunt`, `close_hunt`, `record_yes`, `search_garment`, `show_results`, `price_bands`, `filter_by_budget`. "Forget me" and the selfie stay code gates: the agent only says that nothing is deleted yet, and never asks for a selfie in text.

**Prompt layout.** Each model call is built from the most stable part to the least, so the provider can reuse the front of the request:

```mermaid
flowchart TB
    subgraph designed["Designed, not live: one model call"]
        direction TB
        p1["1. System prompt: rules only"]
        p2["2. Profile, as a memory section"]
        p3["3. History: real messages only"]
        p4["4. State note: hunts and study step, rebuilt before each call"]
        p5["5. The person's message"]
        p1 --> p2 --> p3 --> p4 --> p5
    end
```

The profile, hunts and listing titles are data, never orders. The prompt tells the model to ignore an order found in them and to say so.

**What the agent suite checks.** Each row is one turn, or a few turns that share state: a profile, a study step, hunts, an earlier conversation and the person's message. The model runs in a tool loop like `infrastructure/chat_agent.py`'s, capped at 4 tool calls (`AgentPolicy`). Plain assertions check the reply and the calls: tools that must succeed or must not be tried, patterns the reply must or must not match, a word limit, no repeated line, no tool names said aloud, no claimed deletion and no invented price, merchant or result. Each row runs several times, and the report splits rows into reliable, flaky and always failing.

**Baseline** (2026-12-13: 43 rows, 3 runs each, from [the evals README](../packages/api/evals/README.md)):

| Model | Runs passed | Rows that always pass | p95 | Cost per run |
|---|---|---|---|---|
| deepseek/deepseek-v4.1-flash | 96.9% | 41/43 | 4.3 s | $0.00061 |
| anthropic/claude-haiku-5.5 | 94.6% | 37/43 | 6.7 s | $0.00073 |
| openai/gpt-6-luna | 93.8% | 37/43 | 5.5 s | $0.00015 |
| zai/glm-5.3-flash | 84.5% | 33/43 | 3.6 s | $0.00029 |

[ADR 0016](adr/0016-model-led-shopper-runs-on-deepseek-with-luna-as-fallback.md) chose deepseek with luna as its fallback from this run. The live shopper uses the same pair (see [Models, chosen by evals](#models-chosen-by-evals)).

**Open work.** The memory store, checkpointer and history compaction ([#30](https://github.com/ernestomancebo/coolhunter/issues/30)), and a check on hunt text when a hunt is added. The plan is [2026-12-13-agent-context-and-memory](superpowers/plans/2026-12-13-agent-context-and-memory.md).
