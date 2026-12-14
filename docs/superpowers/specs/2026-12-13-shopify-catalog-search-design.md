# Search the Shopify Global Catalog in the live shopper

Status: approved 2026-12-13. Implements bead `coolhunter-vision-yma` and the memo's M1.

## Why

Today "find me X" gets a "searching arrives in the next update" reply. The live shopper is the routed graph in `entrypoints/shopper_graph.py`, and it does not search. The product page promises "searching for clothes with your facts applied". The catalog will be the Shopify Global Catalog, replacing SerpAPI.

**Goal.** A person can ask for a garment in words and see up to 6 product cards from shops that ship to their country. The search applies the size, budget and colours in their profile. They can ask for more results or a lower price.

**Non-goals.**
- outfit-photo matching
- `pick` and `correction`
- hunts
- the model-led agent

Each of these keeps its current reply.

**Anti-goals.**
- a reply that names a price, shop or item no tool returned;
- Shopify product data kept at rest;
- a model given raw catalog data it could repeat wrongly.

## Approaches considered

- **Where search goes live.**
  - **The routed graph now (chosen):** a `finder` node takes `find` and `revise`. The adapter, use case and cards are written once, and the model-led agent later wraps the same use case as its tools.
  - Model-led agent only: waits on the agent design (#30).
  - Adapter and spike only: no user value yet.
- **Old cards.**
  - **Keep ids, refetch on display (chosen):** prices are always within Shopify's 10-minute limit.
  - Expire cards after 24 h: older chats lose their results.
- **Country.**
  - **A new profile fact (chosen).**
  - Request geolocation: wrong when travelling, and it brings location into the turn.
  - One fixed setting: wrong for everyone but the first user.
- **Binding the catalog's MCP server.**
  - **Our own thin MCP client on httpx (chosen):** it speaks MCP's JSON-RPC and accepts Shopify's result as it is.
  - The official `mcp` SDK or `langchain-mcp-adapters`: both reject every `tools/call` result, because Shopify omits `content`, which the MCP spec requires (see Spike).
  - Waiting for Shopify to fix it: blocks search.
- **Where product details are cached** (owner's decision, 2026-12-13).
  - **A shared Redis, keys expiring after 5 minutes, persistence off (chosen):** the shopper runs as several short-lived Vercel containers, so a cache inside one process misses whenever the card lookup lands on another container than the search. One Redis serves every container, and the finder's search warms the cards wherever they load.
  - The in-process cache alone: no new processor and no network hop, but its hit rate falls with every extra container. It stays as the fallback when no Redis URL is set (tests and any run without the URL); local `just shopper::up` uses the compose Redis.
  - No cache: every card render is a Shopify lookup (about 0.24 s, and a rate-limit risk).

## Spike (2026-12-13)

- **Protocol.** `https://catalog.shopify.com/api/ucp/mcp` is an MCP server (`universal-ucp-mcp`, protocol `2025-11-25`) with the tools `search_catalog`, `lookup_catalog` and `get_product`.
  - A plain JSON-RPC `tools/call` POST works without a session.
  - The agent profile goes in the tool arguments as `meta: {"ucp-agent": {"profile": <url>}}`.
- **Auth.** A client-credentials token (`https://api.shopify.com/auth/access_token`) works but is not required: results were identical without it. We send it, because only clients with a key can ask for higher rate limits.
- **SDKs.** The `mcp` SDK 2.3 and 1.x both fail on `tools/call`. The result has `structuredContent` and no `content`, which their `CallToolResult` model requires.
- **Result shape.**
  - Product `id` is `gid://shopify/p/…`.
  - Each variant has `id` `gid://shopify/ProductVariant/…`, `price {amount (minor units), currency}`, `availability.available`, `seller {name, domain, …}`, `url`, `checkout_url` and `options [{name: Color|Size, label}]`.
  - Results come in pages: `pagination {cursor, has_next_page, total_count}`.
- **Gate.** 10 garment descriptions in the describer's format were searched, with ships-to US and the size, price and gender filters on. 10 of 10 had a relevant item in the top 6, and 7 of 10 had 5 or 6. No SerpAPI comparison was run, by the owner's choice.

## Design

### A search turn

```
route: intent find|revise → finder   (only when catalog_enabled; otherwise coming_soon as today)
finder:
  Intent (the Router's one call, extended) → query, search{garment_class?, colour?, gender?, more}, facts.budget
  SearchRequest ← intent: max price from the message's budget, else none
  FindProducts (use case)
    filters ← request + profile: Size for garment_class, budget (the request's max wins),
              ships_to country, available = true
    CatalogSearch.search(query, filters, cursor) → up to 24 products
    rank: a variant in the person's size first, then a colour of their season, then Shopify's order; keep 6
  reply: a phrasebook line built in code, naming the count and the filters applied, never a price or shop
  part:  data-products {query, filters, cursor, items: [{product_id, variant_id}]}
web ProductsPart → /api/products?ids → API GET /v1/products → CatalogSearch.lookup, through a 5-minute cache → cards
```

- **Revise.**
  - "Show more" reads the latest `data-products` part of the conversation and searches again with its cursor.
  - "Under 50" searches again with its filters and the new max price.
  - With no earlier search, a revise is read as a new find.
- **Missing country.** With no `ships_to` fact, the country comes from the budget currency where that names one country (GBP→GB, USD→US, CAD→CA, AUD→AU, JPY→JP and so on). With no budget, or a currency used in several countries (EUR), the shopper asks once and keeps the open question. It works the way the pending-currency question does today.
- **Results and errors.**
  - No results: a line that names the filters, offering to drop one.
  - Rate limit or timeout: "try again shortly".
  - None of these is a crash.

### Units

- **`domain/catalog.py`.** `SearchRequest`, `CatalogFilters`, `CatalogVariant`, `CatalogProduct`, `CatalogPage`, `ProductRef(product_id, variant_id)` and `Gone(ref)`. Prices are `Decimal` plus a currency; the minor-unit conversion lives in the adapter.
- **`application/ports.py`.** `CatalogSearch` with `search(query, filters, cursor) -> CatalogPage` and `lookup(refs, country) -> tuple[CatalogProduct | Gone, ...]`. The old API's `ShoppingSearch` (SerpAPI) is unchanged.
- **`infrastructure/shopify_catalog.py`.** Our MCP client on httpx:
  - `tools/list` once, to check that the three tools and their `catalog` and `meta` arguments are there; it fails loudly if not;
  - `tools/call` per search or lookup;
  - an optional bearer token, cached and refreshed at 55 minutes;
  - an 8 s timeout and one Logfire span per call that records counts, latency and error code only.

  Tests use hand-written fixtures with fake ids and titles. Recorded Shopify responses are never committed, because the repo is public and Shopify's terms forbid redistribution.
- **Agent profile.** `apps/web/public/.well-known/ucp/profile.json`, declaring `dev.ucp.shopping.catalog.search`, `dev.ucp.shopping.catalog.lookup` and `dev.shopify.catalog.global`. It is served by each deployment, so staging uses its own URL.
- **`ships_to` fact.** In `domain/profile.py`, a country as ISO 3166-1 alpha-2 that never goes stale. The Stylist extracts it, it appears in the profile summary, and "forget my country" drops it. Profiles are JSONB, so no migration is needed.
- **Router reading.** The Router (`infrastructure/gateway_intent.py`) already reads `query` and a stated budget in the same call as the facts. It gains `search: {garment_class, colour, gender, more}` and a stated `country` fact, so a search turn costs no extra model call. This replaces the separate SearchReader first proposed: one call less per turn and the same structured output. New conversation-eval turns cover find and revise.
- **FindProducts.** In `application/find_products.py`: pure, with a fake `CatalogSearch` in its tests. Palette colours are mapped to Shopify colour words for ranking only, never as a filter.
- **Graph.** In `entrypoints/shopper_graph.py`:
  - `choose_route` sends `find` and `revise` to `finder` while `catalog_enabled` is on;
  - the `finder` node is added;
  - new phrasebook lines cover results, none found, asking the country and trying again later;
  - help text and the "coming soon" wording change to match;
  - `data-products` is passed through `ui_stream`.
- **Display.**
  - API `GET /v1/products?ids=` is signed in with Clerk and takes at most 24 ids. It calls `lookup` through the shared catalog cache: Redis when `COOLHUNTER_CATALOG_REDIS_URL` is set, keys expiring after 5 minutes, otherwise the in-process cache (5-minute TTL, LRU, about 2,000 entries). Either way entries are keyed by ships-to country and product id. The finder warms the cache, so a card's first render is a cache hit.
  - The web route `app/api/products/route.ts` proxies it, the way the chat route does.
  - `ProductsPart` in `components/data-parts.tsx` shows image, title, the variant's price and currency, seller name, and "Open in shop" linking to the variant `url` as given. A `Gone` item shows "no longer available".
- **Settings.**
  - `catalog_enabled` (default false)
  - `shopify_catalog_url`
  - `shopify_agent_profile_url`
  - `shopify_api_key` and `shopify_client_secret`, both optional `SecretStr` (`COOLHUNTER_SHOPIFY_API_KEY`, `COOLHUNTER_SHOPIFY_CLIENT_SECRET`)

### Catalog data at rest

The rule: **no standing store of Shopify product data.** Only our references to it are kept, and they go wherever the conversation goes. Product details live only in a cache that forgets them within 5 minutes, inside Shopify's 10-minute limit on prices.

| What | Where | Catalog data? | Deleted when |
|---|---|---|---|
| `data-products` part: query, filters, cursor, ids | message `parts` (Postgres) | ids only | the conversation is deleted, purged after 30 idle days, or on "forget me": the existing paths |
| product details: title, image URL, price, availability, seller, URL | shared Redis (`COOLHUNTER_CATALOG_REDIS_URL`), keys `catalog:{country}:{product_id}`; in-process when unset | yes | after 5 min (every key is written with a 300 s expiry), or on eviction; the instance runs with persistence off, so nothing reaches disk; never in Postgres or Blob |
| images | not stored: the browser loads Shopify's CDN URLs | no | n/a |
| Logfire spans | Logfire | no: counts, latency, error code | Logfire retention |
| spike output | scratchpad, never committed | yes | when the spike ends |
| test fixtures | repo | no: written by hand, fake | n/a |

Tests pin this down:
- the part holds only the query, filters, cursor and ids;
- cache entries expire after 5 min, and every Redis write carries a 300 s expiry;
- a Redis failure reads as a miss and never fails the turn or the cards;
- spans carry no product fields;
- the purge and forget-me tests cover a conversation that holds a `data-products` part.

An id that no longer resolves shows "no longer available" and is not saved again.

### Run policy

- One catalog call per turn, with an 8 s timeout and no retry inside the turn.
- No model call beyond the Router's own.
- The card refetch is outside the turn and at most one lookup of up to 24 ids per message.

### ADR 0017

"Search the Shopify Global Catalog; keep ids, refetch for display".
- It supersedes the search half of ADR 0002 for the shopper.
- It names the new recipient: search words, filters and the ships-to country go to Shopify, never the user key, a name or an email.
- It records the caching terms, the table above, and why the reply never states prices.
- It also records the MCP binding finding.
- It records the cache decision: product details are held in a shared Redis with a 5-minute expiry and persistence off, which makes the Redis provider a processor of catalog data (titles, prices, images, sellers, URLs; never a user key, name, email or query). The privacy notice names that provider when search ships. The provider must offer persistence off and a region next to the API (`pdx1`, AWS us-west-2, per ADR 0015); the owner picks it. It records the rejected options (in-process only, no cache) and the fallback (in-process when no URL is set).

## Rollout

- Ship behind `catalog_enabled`.
- Staging and preview first, where the owner sets the two Shopify env names on Vercel.
- Production after the owner checks it by hand.
- Bead `yma` closes with this decision.

## Left to the builder

- phrasebook wording;
- the currency→country table;
- the palette→Shopify colour words;
- the Router prompt lines for the search fields;
- the card layout, within the fields above;
- the cache library, or a small dict-based TTL cache.
