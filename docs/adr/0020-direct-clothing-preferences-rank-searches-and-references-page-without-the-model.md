# Direct clothing preferences rank garment searches, and a search's reference is paged without the model

The shopper now tailors a garment search to the person. It keeps what they say about clothes as direct preferences, asks at most one missing detail at a time, ranks catalog results by that taste with a reason for each match, and keeps each search as a reference in the conversation. The results workspace pages that reference through its own route, without a chat turn. This builds on [ADR 0017](0017-search-the-shopify-global-catalog-keep-ids-refetch-for-display.md) and [ADR 0018](0018-profile-is-edited-in-the-app-and-the-chat.md).

**Direct preferences sit apart from the quiz.** `Profile.clothing_preferences` holds a shopping department and a list of choices: a colour, material, silhouette, aesthetic or brand, each with a polarity of like, avoid or exclude ("never"). The style quiz keeps its versioned answers and result in its own fact. Neither is copied into the other. The effective view merges them, and where both speak to the same characteristic, the direct choice wins. A retake therefore never overwrites what the person said, and a correction in the chat ("I've gone off wool") takes effect without touching the quiz. Values that match a quiz option are stored under that option's slug, so "Silk and satin" and `silk-satin` are one choice.

**Department is not gender.** The shopping department (mens, womens, unisex or any) filters a search to Male, Female, Unisex or nothing. It wins over the gender fact, which still filters as ADR 0018 says when no department is saved. Saving one never sets the other: a man may shop the women's department, and a department says nothing about who the person is.

**How results rank.** Each candidate gets a score from the person's taste: ±8 for each direct like or avoid it shows, ±4 for each quiz like or avoid, and 0 to 3 for the quiz's archetypes it shows (3 times their summed share, capped at 3). Each characteristic counts once. The sort key is the requested colour, then the size, then palette fit, then the score. The sort is stable, so the provider's order breaks ties. An exclusion removes a candidate whose evidence shows the excluded thing. When the evidence cannot tell, the candidate stays and the card says "Not verified". Reasons name only matched likes, archetypes and a palette shade.

The evidence is the product title and the chosen variant's options (Color, Size, Fit and so on). A structured option overrides the title for its category. The live catalog has no brand, vendor or material field: the 2026-12 probe found none, and Shopify's documentation lists none. The documentation also marks description and metadata as inferred, so we do not use them as evidence. A brand preference is therefore kept and shown to the model, but it never scores.

An exact-match search keeps the provider's order and ignores the style score. This is deliberate: nothing verifies that a candidate is the exact item, and the provider's relevance is the better guess. Exclusions and reasons still apply.

**One writer at a time per profile.** Every profile write goes through `ProfileStore.mutate(user_key, transform)`. It reads the latest profile and applies the change on one connection, under a transaction-scoped Postgres advisory lock on a hash of `coolhunter.profile:` plus the user key, so the lock holds across every container. A quiz confirmation, a My Profile edit and a chat save made at the same moment all survive. Forget-me takes the same lock. A model call never runs inside the lock.

**Older readers ignore new keys.** `Profile` ignores unknown top-level keys when it reads (nested models still reject them), so a profile written by a newer version still loads in an older one. Rollback constraint: a build from before this change (before PR A, #75) cannot load a profile that holds `clothing_preferences`, so rolling back below it breaks every user who has saved a preference. A build that does read it, but predates a later key, drops that key the next time it saves.

**What the model may save.** A chat save needs evidence: for each field, the exact words of the person's latest message, and those words must state the value ("Canada" for CA, "medium" for M, a colour's own name). A size also needs its garment class named, or the pending question must ask for it. Nothing personal is saved while the search is for someone else, or when the message speaks of another person. A save scoped to the search changes only that search. The season, a forget and a clear-all are always refused in the chat. Known gap: within one turn, a personal save made in an earlier model round still stands if a gift search comes in a later round and the message names no one else. The fix is to defer profile writes until the turn ends, and it is tracked as a follow-up.

**The model receives no account identifier.** Gateway requests carry no user field and no per-user header. The anonymous key (an HMAC of the account id) is used only to store data, as the checkpointer thread and the store namespace. The model sees the profile and the compact style summary that the privacy notice lists, but never the quiz answers or scores.

**Search references and direct paging.** A search's `data-products` part is its reference. It holds:

- a generated id and a title;
- the query and filters;
- the provider's cursor;
- the product ids with one match (reasons, unverified) for each;
- the typed request and the rank criteria it ran with.

It never holds a title, price, shop or URL. `POST /v1/conversations/{id}/searches/{search_id}/pages` takes only `{cursor}` and returns the next batch.

There is no signed token. Ownership comes from loading the signed-in user's own conversation, so another user's, a deleted or a purged conversation is a 404. The cursor is the provider's own: opaque, at most 2048 characters, with no control characters. A tampered cursor can only page the caller's own recorded query and filters.

A page never calls the model, never writes to the conversation, and never touches the agent's pending search. It makes one provider call: a batch whose every product was excluded comes back empty with its cursor, and the client pages on. A cursor the provider no longer takes is a 409 `stale-page` that carries the search's first batch fetched again; the client replaces its pages with it. A stale page is never more than two provider calls, and the restarted batch is never read past.

Without a Shopify token, the catalog caps a batch at 10 products whatever limit is asked (the docs allow 50), so the workspace assumes no batch size.

**Retention.** These copies live with the chat:

- A search reference is a message part, so it is deleted with its message: when the conversation is deleted, purged after 30 idle days, or on forget-me.
- The stored request and rank criteria are copies of the person's taste signals (season, likes and dislikes, quiz affinities), and they stay with the chat even if the quiz is later redone or cleared.
- A search in progress, kept in the agent's checkpoint with its one pending question, is dropped after 30 days without a change. The daily sweep then prunes each thread to its latest checkpoint, so no older copy outlives it by more than a day.
- Hunts (saved searches) and the agent's working notes stay until forget-me, as before.

**Considered and turned down:**

- **An HMAC-signed page token.** It adds a key to rotate and adds nothing: ownership is already proved by loading the user's own conversation, and the only thing a forged cursor can reach is the caller's own search.
- **Paging through a chat turn ("show me more").** Every page would cost a model call and a turn. Chat "more" still works for the latest search.
- **Keeping direct preferences inside the quiz fact.** A retake or a clear would erase what the person said.
- **Reading the department from the gender fact, or the reverse.** It conflates who someone is with where they shop.
- **Using the catalog's inferred description and metadata as evidence.** Shopify marks those fields as inferred, so a reason drawn from them could be wrong.
- **Deferring every chat save to the end of the turn.** It closes the gap above, but it breaks the search that runs again in the same tool call once a country is answered.
- **Sending the anonymous key to the gateway as the `user` field.** It might help abuse tracking, but no use for it exists yet, and it would be one more identifier leaving us.

**Costs.**

- A second taste store to keep consistent with the quiz.
- Ranking weights set by hand, which only shopper feedback can validate.
- A lock that holds a pooled connection while it waits, with no `lock_timeout`.
- Taste copies kept in conversations for up to 30 days.
- Brand preferences that cannot score until the catalog exposes a brand.
- The cross-round evidence gap above.

## Addendum, 2026-12-21: direct clothing preferences and the shopping department were dropped

Two decisions above no longer stand. **Direct preferences sit apart from the quiz** and **Department is not gender** were removed from the product, and the code that carried them is gone: `Profile.clothing_preferences`, the shopping department, the "never" exclusion from a direct choice, the ±8 direct weight, the My Profile "Clothing preferences" card, the chat's saving of them (the `clothing` argument of `save_profile_facts`, its evidence rows) and the department question of profile enrichment.

Why: a search does not need them. It runs from the request, the country, the currency, the size, the budget, the gender and the style quiz result, and nothing in the product asked for the extra input. The My Profile card was never designed as a screen, and the chat path to the same facts asked the person one more question on every new search.

What stays from this ADR: the quiz result still ranks (±4 for a like or avoid, 0 to 3 for archetypes), exact searches keep the provider's order, the search references and their direct paging, the single writer per profile, the evidence rule for chat saves, and the gender fact as the only profile filter by department. A message may still state a catalog gender for one search.

Rollback and old rows: `Profile` still ignores unknown top-level keys when it reads, so a row saved while these existed loads, and its `clothing_preferences` and department are never read. A write that changes the profile leaves them out of the stored row; a write that changes nothing leaves the row as it was. Forget-me still empties the profile. A search recorded earlier with `source: "direct"` in its rank criteria no longer validates, and one with a `department` in its request loses the request: the part still loads (an invalid piece is dropped on its own), but a part without readable rank criteria is not found when the workspace asks for its next batch (404), because it cannot be paged the way it was ranked. Search references were introduced in this unreleased milestone, so no released record lacks them.

The exclusion machinery went with the "never" choice, since nothing else set it: request exclusions, the "Not verified" note on a card (`unverified` in a match), reading past an all-excluded batch, the `none_matched_exclusions` reason and its reply. A batch that comes back empty still carries its cursor, and the client pages on. The earlier sentences of this ADR that mention exclusions, `unverified` or "Not verified" no longer describe the code.
