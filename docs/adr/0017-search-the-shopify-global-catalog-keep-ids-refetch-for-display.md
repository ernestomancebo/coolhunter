# The shopper searches the Shopify Global Catalog, keeps only ids, and refetches product details for display

The live shopper now searches the Shopify Global Catalog in place of SerpAPI shopping. A `finder` node takes the Router's `find` and `revise` intents and calls `search_catalog` on `https://catalog.shopify.com/api/ucp/mcp`, behind the `catalog_enabled` setting (off by default). It returns up to 6 product cards from shops that ship to the person's country, with the size, budget and colours of their profile applied. This replaces the search half of [ADR 0002](0002-describe-garments-and-search-shopping-instead-of-an-embedded-catalog.md) for the shopper. The older photo-matching API keeps SerpAPI, and the describer is unchanged.

**What Shopify receives.** The search words, the filters (size, colour, gender, a maximum price and its currency, available only) and the ships-to country. It never receives the user key, a name or an email. The agent profile that names us (`/.well-known/ucp/profile.json`, declaring `dev.ucp.shopping.catalog.search`, `dev.ucp.shopping.catalog.lookup` and `dev.shopify.catalog.global`) is public. A token from `https://api.shopify.com/auth/access_token` is sent when `COOLHUNTER_SHOPIFY_API_KEY` and `COOLHUNTER_SHOPIFY_CLIENT_SECRET` are set; the catalog answered the same without one in the spike, and a key is needed only for higher rate limits.

**The country.** The ships-to country is a new profile fact (`CountryFact`, an ISO 3166-1 alpha-2 code). It never goes stale. Only "forget my country" clears it: a message that names every other kind of fact is not read as "delete everything?". A confirmed "forget me" still deletes the whole profile. With no country, the shopper reads it from the budget's currency where one currency names one country, and otherwise asks once. Request geolocation was rejected because it is wrong when travelling and brings location into the turn. One fixed country was rejected because it is right only for the first user.

**What we keep.** No standing store of Shopify product data. We keep our references to it, and they go wherever the conversation goes.

| What | Where | Catalog data? | Deleted when |
|---|---|---|---|
| `data-products` part: query, filters, cursor, `{product_id, variant_id}` ids | message `parts` in Postgres | ids only | the conversation is deleted, purged after 30 idle days, or on "forget me": the existing paths |
| Product details: title, image URL, price, availability, seller, URL | shared Redis, keys `catalog:{country}:{product_id}`; in-process when no Redis URL is set | yes | after 5 minutes (every key is written with a 300 s expiry), or on eviction; the instance runs with persistence off; never in Postgres or Blob |
| Images | not stored: the browser loads Shopify's CDN URLs | no | n/a |
| Logfire spans | Logfire | no: counts, latency and error code only | Logfire retention |
| Test fixtures | repo | no: written by hand with fake ids and titles | n/a |

A card is drawn from ids: the web app asks `GET /v1/products` for the ids, the API looks them up through the cache, and prices are therefore always within Shopify's 10-minute limit. An id that no longer resolves shows "no longer available" and is not saved again. Expiring old cards after 24 hours was rejected because older chats would lose their results. Tests pin the rule down: the part holds only the query, filters, cursor and ids; cache entries expire after 5 minutes; spans carry no product fields; and the purge and forget-me tests cover a conversation that holds a `data-products` part.

**The cache is a processor.** The shopper runs as several short-lived Vercel containers, so a cache inside one process misses whenever the card lookup lands on another container than the search. One shared Redis, set with `COOLHUNTER_CATALOG_REDIS_URL` (`redis://` or `rediss://`), serves every container, and the finder's search warms the cards wherever they load. The Redis provider therefore processes catalog data (titles, prices, images, sellers and URLs, never a user key, name, email or query). The privacy notice names that provider when search ships. The provider must offer persistence off and a region next to the API (`pdx1`, AWS us-west-2, per [ADR 0015](0015-api-runs-beside-the-database.md)); the owner picks it. Locally, the compose `redis` service runs with persistence off and 64mb allkeys-lru. We rejected the in-process cache alone, whose hit rate falls with every extra container, and no cache, where every card render is a Shopify lookup (about 0.24 s, and a rate-limit risk). The in-process cache stays as the fallback when no Redis URL is set.

A Redis failure reads as a miss and never fails the turn or the cards, and the log carries only the exception type. The known cost: a Redis that is down can add about 2 to 4 seconds to a call, outside the 8-second catalog budget.

**The reply never states a price, shop or item.** The text of a search turn is built in code from the phrasebook: it names the count and the filters applied. Prices, shops and items appear only on the cards, which come from the lookup. A model is never given raw catalog data it could repeat wrongly, and the Router's one call is extended with the search fields, so a search turn adds no model call.

**Run policy.** One catalog call per turn, with an 8-second timeout and no retry. The one exception is a "show more" whose cursor Shopify no longer accepts: the search is run once more without it. The card lookup is outside the turn.

**Binding the catalog's MCP server.** We wrote a thin MCP client on httpx instead of using the official `mcp` SDK or `langchain-mcp-adapters`. The spike found that both reject every `tools/call` result, because Shopify returns `structuredContent` and omits `content`, which the SDK's `CallToolResult` requires (SDK 2.3 and 1.x). A plain JSON-RPC `tools/call` works without a session. Waiting for Shopify to fix it would have blocked search. The cost is that we own the protocol handling, and the client checks the three tools with `tools/list` and fails loudly if they change.

**The spike (2026-12-13).** Ten garment descriptions in the describer's format were searched with ships-to US and the size, price and gender filters on. Ten of ten had a relevant item in the top 6, and 7 of 10 had 5 or 6. No SerpAPI comparison was run, by the owner's choice.

**Costs.** A dependency on Shopify's terms and rate limits, a new processor of catalog data, and cards that depend on a lookup at display time. Shopify's terms forbid redistribution, so no recorded response is committed.
