# Personalized search and progressive profile enrichment

[Issue #69](https://github.com/ernestomancebo/coolhunter/issues/69) · Design for review

## Intent

A shopper should receive useful search results even with an incomplete profile. The assistant progressively learns explicitly stated preferences in normal shopping conversations, immediately applies them to relevant searches, and remembers them across conversations. Confirmed colour, style and fragrance quiz results improve results for shoppers who have completed them.

Issue #69 is delivered in two sequential milestones. Milestone 1 delivers progressive profiling and personalized garment search through Shopify. Milestone 2 extends the same profile and conversation architecture with personalized fragrance discovery through 10ML MCP. Each milestone has an independently usable release and an implementation plan. Wardrobe capture and learning from observed behaviour are subsequent iterations ([#70](https://github.com/ernestomancebo/coolhunter/issues/70), [#71](https://github.com/ernestomancebo/coolhunter/issues/71)).

## Current foundation

- My Profile and the model-led Shopper already share a profile store. Country, currency, gender, garment-class sizes, measurements, budget, match preference, confirmed season and quiz facts are available.
- `ShopperTools.save_profile_fact` saves individual shopping facts. `search_garment` calls `FindProducts`, which uses country, gender, size, budget and requested colour, and ranks by variant and seasonal palette. Country and a usable search description are sufficient. The independently stored currency currently does not reach this search when a budget is absent.
- The model-led Shopper's LangGraph loop alternates model calls and tool execution, with a four-tool-call default per turn. It currently excludes both quiz facts from model memory.
- The existing 10ML REST adapter supplies the fragrance quiz and its deterministic ranking. The [10ML MCP](https://mcp.10ml.com/tools) also offers contextual recommendations, similarity, alternatives and comparison.
- The catalog returns product titles, variant options and images today. Material, cut, pattern and other style characteristics are usable only when supported by actual provider evidence.

## Approaches

1. Prompt-driven collection: extend the current agent prompt and rely on the model to decide which questions and facts to save. This is a small change, with greater variation in question ordering, persistence and search behaviour.
2. Structured profile enrichment within the existing ReAct-style agent: application services compute missing details, validate facts, construct searches and rank the candidates. The model interprets language, calls tools, and phrases the next question naturally. This is the selected approach, because it retains a conversational experience with predictable, testable behaviour.

Reuse the existing LangGraph orchestration and hexagonal boundaries. The ReAct-style tool loop remains the single conversational entry point. Application use cases hold the policies; catalog and profile-store ports hide providers. Domain code holds deterministic scoring and preference validation. Tool results and user-visible cards carry evidence.

```mermaid
flowchart TD
    U[Shopper] <--> A[Model-led Shopper]
    A <--> E[Profile enrichment]
    E <--> P[(Profile store)]
    A --> G[Garment search]
    A --> F[Fragrance discovery]
    P --> G
    P --> F
    G <--> S[Shopify catalog]
    F <--> T[10ML MCP]
    G --> R[Garment ranking]
    F --> Q[Fragrance ranking]
    R --> C[Conversation results]
    Q --> C
    C --> A
```

## Milestone 1 — Clothing

### Progressive profile enrichment

#### Conversation policy

Return initial results as soon as the current request can be fulfilled. Ask one relevant missing detail after results. If required information is missing, ask for that first and resume the pending search when the shopper answers. A user may decline any optional question, skip all quizzes or redirect the conversation.

| Search context | Required | Useful progressive facts |
| --- | --- | --- |
| Garment search | Country to ship to, garment description | Shopping department, size for that garment class, preferred colours, price range |
| Fragrance discovery | Requested scent, intent or occasion sufficient to search | Favourite perfumes, liked and avoided notes, desired impression, projection |
| Named fragrance lookup or comparison | The fragrance identity or identities | None needed to answer the lookup |

Country is the destination for delivery, not the user's physical location. Use the existing country/currency inference rules when applicable. When a newly stated personal shopping country has a standard currency and there is no explicit currency preference, offer or apply that editable default and acknowledge it. An explicitly selected currency wins over a default. Send currency context to Shopify even without a budget. Resolve ambiguous currency for a stated price cap before applying that cap.

For garment discovery, ask for the shopping department and then the relevant size when missing, before lower-value taste details. An explicitly confirmed shopping department (men's, women's, across departments, or unisex only) is a shopping preference, independent of a person's gender identity. Reuse the saved gender's established department mapping as a default when there is no explicit department preference. Across departments applies no gender filter, and unisex-only applies the Unisex filter when explicitly requested. Keep an explicitly stated non-binary gender and its existing no-filter semantics. Ask about desired colours or style when they would improve the current search. A known colour season lets the system rank suitable shades without asking for a preferred colour. Budget is optional unless the user requests a price-constrained search. Fragrance discovery needs no shipping country or currency; these become relevant for merchant searches.

Example:

> Shopper: I'm looking for a leather jacket.
>
> Assistant: Which country should it ship to?
>
> Shopper: Canada.
>
> Assistant: Here are six options that ship to Canada. Do you usually shop men's, women's or across departments?
>
> [View results] — automatically opens the results panel on desktop.
>
> Shopper: Men's.
>
> Assistant: Here are some tailored options. What jacket size do you wear?
>
> [View updated results] — replaces the active panel results.
>
> Shopper: Medium. I prefer black.
>
> Assistant: I've narrowed it down to black leather jackets in medium.
>
> [View updated results] — replaces the active panel results.

The answer to a personal profiling question confirms that fact; acknowledge successful saves. A clearly first-person general preference can also be saved when volunteered. A current request such as "find a red jacket" supplies a red search constraint, while "I prefer black" supplies a persistent preference. Gift requests, shopping for somebody else, temporary travel destinations and one-off exceptions remain scoped to the search. Ask a clarification if personal intent is ambiguous and persistence would matter. Existing profile values and explicit user instructions take priority over assumptions.

#### Structured data and operations

Extend the existing profile model and edit API with independently confirmed taste facts covering shopping department, colour, material, silhouette, aesthetic, favoured brands, and fragrance favourites, liked/avoided notes and projection. Values carry their category, preference polarity where relevant, and confirmation timestamp. Reuse the quiz's canonical vocabulary and normalized provider identities where possible; preserve clearly named shades, brands and fragrance identities. Directly stated preferences can be added, corrected or removed through chat and My Profile. Multiple confirmed values per category are allowed, with deduplication and explicit replacement/removal for corrections. Measurements, gender, country, currency, sizes, budget and match continue to use existing types.

Quiz results retain their original version, scored answers and confirmation semantics. Compute the effective preference view from the directly stated facts and quiz data. Direct preferences take precedence for the same characteristic, and an explicit correction or avoidance wins over an inconsistent positive preference. Retaking a quiz updates its own result; present any conflicting direct fact to the shopper when a clarification is useful. Do not derive new archetype scores or fragrance family percentages from incomplete chat answers. The existing quiz clear operation clears its quiz fact. Provide a clear control for directly stated preferences, including in the profile deletion flow.

The enrichment use case returns at most one useful, unanswered question for the search context and the current effective profile. Its decision is based on required fields, relevance, known values and prior question outcomes. Keep pending search criteria and the question's target field as structured conversation state, sufficiently durable to resolve the next turn and survive history compaction. A declined or ignored optional question is suppressed for that hunt or search context; when a different task genuinely calls for that fact it can be offered again. A redirected request replaces pending search state. Track active request and personal profile independently; persist a validated personal fact and execute a refinement in the same turn where appropriate. Concurrent My Profile edits and chat writes must preserve each other's independent facts.

The model receives only a compact view of the confirmed preferences it needs, pending request state and the application-selected question. It uses typed tools to propose updates and searches, and the application validates categories, values, scopes and save outcomes. Update effective preferences after a save within the same turn, and load the latest profile on every new turn. A batch of explicitly provided facts can be saved in one bounded operation to leave room for the requested search within the existing turn budget. Search, validation and saving remain independently testable.

### Personalized garment search

Use the existing Shopify catalog and product-card pipeline. Add typed fields for search-specific constraints including garment class, colour, gender/department, size, budget, currency, country and match mode. Current-request constraints override saved defaults and remain available for revisions and pagination. Search-specific overrides for someone else suppress the shopper's personal style, size, palette and shopping department unless the user explicitly asks to use them.

For an open-ended or similar-style request, construct the query using the requested garment and a small set of relevant effective preferences (for example a structured leather jacket). Avoid sending an exhaustive profile or making every liked characteristic a required catalog filter. If the shopper asks broadly for a recommendation, the agent can propose a concrete garment grounded in the profile and search it. For exact searches, preserve the requested identity, material, colour and other identifying terms.

Build a normalized garment-evidence view from the title, reliable structured product metadata and variant options. Check the provider's exposed fields with a bounded integration probe before extending the adapter. Use a small versioned vocabulary mapping style archetypes to observable cut, details, silhouette, patterns and aesthetics. Match directly selected materials, colour groups, silhouettes and aesthetics against actual evidence. No additional model call or image inference is required for ranking. Missing evidence remains neutral. A saved preference is soft guidance; explicit requested constraints or explicit exclusions in the current request determine eligibility where verifiable. A saved dislike reduces ranking and a stated absolute avoidance excludes verified conflicts. With sparse garment metadata, an otherwise relevant garment with an unknown characteristic can appear with a clear unverified attribute indication. If the user explicitly requests verified absence as a condition, withhold candidates lacking evidence for that condition. Preserve the existing fragrance ranking's conservative exclusion of candidates without scent evidence when avoided notes are specified.

Retain the existing variant selection and size/availability/seasonal palette ordering. Seasonal colour compatibility is a rank signal; liked colours remain distinct from flattering colours. Within otherwise eligible and comparable matches, use a bounded deterministic style score based on weighted quiz affinities and more specific directly stated preferences. For exact requests, preserve verified identity and request relevance ahead of soft style ranking. Preserve provider relevance as a stable fallback and tie-breaker. Return a short list of evidence-backed reasons with the results, such as structured silhouette, leather, or a palette-compatible shade. Do not claim a match for an absent attribute.

Maintain bounded pagination, cache lifetime and product-reference persistence from ADR 0017. Refinement after a newly provided fact runs the updated query and filters from the first page; "more" continues the original search cursor. A transient search context must remain local to the conversation.

### Search results workspace

The conversation contains a compact, keyboard-accessible **View results** button for each search response, with the search title and the number of candidates returned. Product imagery, prices, merchants, availability, applied filters and evidence-backed match reasons appear in a separate results panel. On desktop, the panel opens automatically for a newly completed search or refinement and preserves the chat and composer beside it. Closing the panel returns space to the chat, and a button can reopen its associated result set. Buttons on older messages reopen those searches independently; simply viewing a historical search does not change the current conversational hunt.

Show products in a responsive e-commerce grid with six products per visible page, previous/next controls, the current page, and applied search criteria. Use the existing Shopify cursor and rank the returned candidate batch before presenting its pages; browse the already returned references first, then fetch the next batch through a signed-in application endpoint without an LLM call or new chat message. The server resolves the owned conversation and immutable search reference, using its recorded query and filters. Do not assume a total catalog count. Reopening a reference restores the last viewed page for that session; a newly refined search opens at page one. Display loading, empty, unavailable, retryable error and end-of-results states inside the panel. Refetch details using the existing product-reference/cache policy and preserve merchant links unchanged. Ignore late responses from a prior selection, and clear panel state when changing conversation or forgetting the account.

At mobile widths, use a full-screen result view that the shopper can close to return to chat. New searches open automatically on desktop; on mobile the reference button opens the dedicated results view without interrupting the conversation. Reuse the project's Motion library, shared transition presets in `apps/web/lib/motion.ts`, and reduced-motion provider for panel opening/closing and restrained card transitions (at most 0.4 seconds). Keep focus in the desktop chat unless the user explicitly opens the panel; support keyboard navigation, Escape, focus restoration, and modal focus management on mobile.

Approved interactive concept: `.superpowers/brainstorm/92191-1797807509/content/search-results-panel-v1.html` (illustrative catalog data). The same panel infrastructure will support fragrance results and comparisons in Milestone 2.

### Milestone 1 acceptance

- An incomplete or empty profile can reach garment results after supplying the minimum required search information, and relevant follow-up answers refine results and enrich the profile.
- The agent and My Profile share confirmed clothing preferences, including conversationally collected facts and confirmed style and colour quiz results.
- Explicit search requirements and available product evidence drive Shopify retrieval and deterministic ranking, with grounded reasons, product-reference buttons and the separate automatically opening results panel. Paging works independently of the agent, including when reopening older searches.
- Verify country and currency handling, category-specific size, department, budget, direct preferences, quest state, declines, redirects, gifts, exact and similar searches, and persistence and deletion through the existing shopper entry point.
- Release the clothing milestone before introducing the fragrance MCP tools or fragrance-specific conversation results. Fragrance quiz and preview continue to use the existing functionality during this milestone.

## Milestone 2 — Fragrance

Expose a small typed set of read-only 10ML MCP operations through the existing shopper tools and a provider-independent port:

| Intent | 10ML operation |
| --- | --- |
| Discover from favourite scents, notes and context | `recommend_perfumes` |
| Find a described fragrance or note combination | `search_perfumes` |
| Find similar scents, with an optional direction | `find_similar_perfumes` |
| Locate an alternative from another house | `find_perfume_alternatives` |
| Inspect a named fragrance | `get_perfume` |
| Compare named fragrances | `compare_perfumes` |

Send only relevant explicit search terms, preference tags and fragrance identities to 10ML. Use the saved fragrance preferences as context for discovery together with the current occasion and scent request. A clothing colour season is distinct from a wearing season. Shopping department is distinct from a fragrance's marketed audience; use an audience constraint when the shopper asks for it.

Reuse the deterministic fragrance ranking rules (40% verified favourite evidence, 30% selected notes, 15% mood/impression, 10% occasion and 5% projection), omitting unsupported signals from the denominator. Adapt the scoring inputs to accept partial direct preferences without requiring a complete quiz. Respect explicit avoided notes and fragrance-free preferences. An explicit named lookup or comparison is still allowed and can explain a known conflict with the saved preferences. Exclude favourites from new discovery candidates where appropriate; allow them in explicit lookup and comparison. Keep concentration-specific identities and never substitute a flanker. A missing catalog characteristic stays unknown. Provider similarity should remain the primary relevance signal for an exact similarity request, with profile ranking applied to comparable candidates. Results should include verified reasons and linked 10ML attribution.

Retain the existing REST adapter for quiz preview. The MCP adapter uses an allowlisted tool surface, structured response validation and the same bounded reliability policy as the REST adapter: limited concurrency, cache with expiry, retry on transient failures using Tenacity, jitter, Retry-After and overall deadlines. Budget total upstream calls within a turn; avoid unbounded fan-out and use a provider-unavailable outcome when necessary. No account identifiers or complete profile contents reach the catalog.

Introduce a fragrance result data part with reference identities (house, name, concentration and provider ID) and enough local reason information for the conversation. Keep raw provider response data in the existing bounded cache concept; use references to recover current details for display, with a graceful unavailable state. Reuse the search-reference buttons and results workspace from Milestone 1. Show fragrance details, provider link, matching reasons and a comparison presentation when requested.

Proposed scope decision for approval: complete #69 with 10ML discovery, similarity, alternatives, details and comparison. Schedule merchant and sample purchase lookup as a follow-up, subject to a bounded Shopify capability check for exact house/name/concentration matches and shopper country/currency. When added, use actual catalog merchant links, availability and prices. An olfactory profile describes the fragrance itself.

### Milestone 2 acceptance

- Add directly confirmed fragrance facts to the progressive profile enrichment service from Milestone 1. Existing confirmed fragrance quiz results and the new direct facts guide discovery, even with an incomplete profile.
- The existing ReAct-style agent uses 10ML MCP for contextual discovery, similar scents, alternatives, named details and comparisons, with deterministic ranking where relevant.
- Verify exclusions, partial records, exact concentration, context-specific overrides, provider errors, linked attribution, and the appropriate fragrance result cards through the normal conversation.
- Release the fragrance milestone independently after the clothing milestone is available. Merchant lookup remains a proposed follow-up.

## Preservation and evaluation

- Use the same profile store for My Profile, onboarding and chat. Older and empty profiles remain valid. Existing clear, retake and forget-me paths preserve their semantics and also remove the new facts/state when appropriate.
- Use existing chat privacy and retention rules; review/update the privacy notice for model-visible confirmed taste information and contextual 10ML MCP requests. Keep provider details, complete profile data, search text and tool results out of operational traces; use counts, latency and error classifications.
- Maintain the current bounded agent tool budget and quota enforcement. The tool-call loop is free to decide the next action within that budget. No new agent or separate conversation is needed.
- Use the existing catalog, profile, agent and conversation evaluation entry points. Check initial search with an empty profile, partial onboarding, multi-fact answers, decline and redirect, repeat search and persistence, known profile, gift and temporary overrides, country/currency ambiguity, size per class, palette and taste disagreement, exact and similar garment searches, explicit dislikes and unknown attributes.
- Fragrance scenarios cover no quiz, confirmed quiz, direct favourites, avoided scents, unknown characteristics, exact concentration, named comparison, explicit override, empty results and transient provider failure. Ensure provider attribution and result data parts are correct.
- Measure turns to first useful result, repeated optional questions, valid confirmed fact writes, proportion of candidates with supported match reasons, and relevance of results for agreed profile scenarios. Establish a baseline in the existing evals before tuning weights. Wardrobe assessment scenarios and behaviour-based learning experiments belong to the subsequent iterations.

## Implementation boundaries

Prepare a separate implementation plan for each milestone. The clothing plan establishes shared profile enrichment, conversation state and contextual search inputs alongside deterministic garment personalization. The fragrance plan adds its category-specific preference facts, 10ML MCP operations, fragrance scoring inputs and conversation result parts. Both plans choose exact type/module names, migration details and bounded provider probes within the existing architecture. Each milestone is verified through the normal shopper entry point and delivered as its own pull request. Reuse existing facts, quiz scoring, catalog clients, stores, adapters and card infrastructure wherever supported.
