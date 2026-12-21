# 10ML MCP probe: findings

Probe run on 2026-12-21 against `https://mcp.10ml.com/mcp`, to decide whether the shopper should use the MCP instead of the REST adapter (`infrastructure/tenml_catalog.py`). About 40 paced calls (one every 1.2 s) over a few minutes, read-only, search terms only: no account data left this machine. Throwaway scripts, not committed.

## What the MCP is
- Streamable HTTP, JSON-RPC, no key or token. Initialise, send `notifications/initialized`, then `tools/call`. Responses carry `structuredContent` and a text copy.
- 15 read-only tools. The six in the spec: `recommend_perfumes`, `search_perfumes`, `find_similar_perfumes`, `find_perfume_alternatives`, `get_perfume`, `compare_perfumes`. Others: `perfumes_by_note`, `pick_for_occasion`, `find_gift`, `explain_note`, `get_house`, `list_houses`, `suggest_layering`, `explain_perfume_term`, `search_guides`.
- Warm latency 25-450 ms per call, similar to REST.

## Is it better than REST?
The data is the same backend; the transport is not the gain, the operations are.
- REST has no `recommend` or `compare` route (both 404). It has search, lookup, similar, alternatives and the note filters.
- `recommend_perfumes` takes liked and disliked perfumes, liked and avoided notes, occasion, season, style, gender and family, and echoes the taste it used. With no input it still returns picks (6,018 in the index). This is what the cold-start questions need.
- `compare_perfumes` returns shared and unique notes, shared accords, differences and a closeness verdict in one call. REST would need two lookups and our own diff.
- `search_perfumes` filters on `notes_include` and `notes_exclude` directly.
- Results are richer: note pyramid, seasons, occasions, styles, longevity, projection, concentration, other versions, and links to 10ml.com.

## Problems found (each needs a guard in our adapter)
1. A bare name resolves to one concentration and says `exact: true`. "Sauvage" returned the EDP; "Sauvage Eau de Toilette" returned the EDT. We must compare the returned `id` and `concentration` with the identity the person asked for, and use provider ids for every follow-up call (get, compare and recommend all accept ids).
2. Errors come back as HTTP 200 with `isError: true` and a plain sentence. The adapter must read `isError`, not the status code.
3. Coverage has holes at the house level. "Bleu de Chanel" and a Chanel search both answered "not covered by the 10ML Fragrance Index" (REST gives a 400 for the same). That is "not in the index", not an outage, and the shopper must say so instead of retrying or guessing.
4. A lookup for an unknown name returns `found: false` plus unrelated `suggestions`. They must not be shown as the item asked for.
5. The `why` on each recommended pick is one generic line shared by every pick. We build our own reasons from the ranking rules, as ADR 0019 already says.
6. Alternatives are editor-curated and short: two results for Aventus although five were allowed.
7. Links carry `utm_source=mcp` tags. Attribution is satisfied by showing the link; decide whether to keep the tags.

## Not probed yet
- Whether avoided notes truly exclude in `recommend_perfumes` (spot-check: first picks listed no patchouli, not proven).
- Cursor paging, locale, the `steer` and `closeness` options, gender and audience filters.
- Rate limits and `Retry-After` on this endpoint, and session expiry. The provider terms ask for paced use and notice before heavy traffic.

## Recommendation
Use the MCP through one provider-independent port, for all fragrance operations. Keep the Tenacity retries, the five-minute cache and the cooldown from the REST adapter, add the identity guard (1), read `isError` (2) and map "not covered" to its own result (3). Leave the quiz preview on its current REST path until the new port has shipped, then move it so there is one adapter.
