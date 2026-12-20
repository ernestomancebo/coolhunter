# The fragrance quiz uses 10ML and deterministic ranking

The fragrance quiz captures seven sets of preferences in My Profile. The API derives Fresh, Floral, Amber and Woody affinities and ranks fragrance candidates using a documented weighted heuristic. Named favourites and explicitly chosen scents carry the largest weights. Mood, impression, occasion and projection contribute secondary evidence. A fragrance-free answer suppresses discovery and explicitly avoided scents exclude known matches. Unknown catalog characteristics stay unknown.

The [10ML Fragrance Index](https://10ml.com/perfume-api) is the initial reference source. Its REST API supplies structured olfactory profiles and permits commercial application usage and caching with attribution. The request inputs are perfume identities or fragrance search terms. The adapter keeps shopper keys and complete profile data internal. It uses Tenacity to retry transient failures within a bounded deadline, respects Retry-After and caches successful responses for up to five minutes. The [provider terms](https://mcp.10ml.com/terms) ask for paced usage and advance notice before heavy traffic. A provider outage still permits confirmation of the shopper's preferences.

Only quiz confirmation writes the fragrance fact, using the existing profile store. Preview candidates and supplier responses are temporary. Exiting or abandoning a retake preserves previously confirmed preferences. Clear and account forget remove the fact. The application shows linked 10ML credit where it displays provider data. The quiz uses scent affinities to guide discovery, and the shopper can assess personal fit by sampling.

This decision builds on [ADR 0018](0018-profile-is-edited-in-the-app-and-the-chat.md). The [research memo](../memos/fragrance-personality-and-preferences.md) records the research, provider comparison and scoring hypothesis. The next milestone adds Stylist personalization and Shopify merchant lookup, subject to retailer coverage.

Costs include reliance on a third-party reference service, imperfect coverage of perfume variants, estimated scent characteristics and the need to validate ranking quality through shopper feedback.
