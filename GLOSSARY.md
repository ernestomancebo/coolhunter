# Coolhunter Vision

Given a street photo, find the clothing in it, group it by person, and describe each garment in words, search shopping listings for it, and keep the listings that look most like it. Nothing is generated.

## Language

### Input

**Photo**:
The street image a user submits. One photo can show several people.
_Avoid_: Snap (only inside the OCEANS evaluation docs), image, picture

**Person**:
A human detected in a photo. A photo has zero or more people.
_Avoid_: Individual, subject

### What the photo contains

**Garment**:
One piece of clothing or accessory found in a photo, with a class, a location and a confidence. A pair of shoes worn by one person is one garment with two instances.
_Avoid_: Item, clothing, article

**Piece**:
A garment cut out of a mask that spanned several people, one piece per person.
_Avoid_: Fragment, split

**Crop**:
The cutout of a garment that is embedded and searched.
_Avoid_: Piece (for the cutout), patch

**Person crop**:
The part of a photo inside one person's box, with its real background, used to describe all of that person's garments in one go. It shows a face, so where it may go is limited by a recorded decision.
_Avoid_: Person cutout, person image

**Outfit**:
The garments assigned to one person.
_Avoid_: Look, ensemble

### Taxonomy

**Class**:
One of our 12 garment labels (bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear, scarf/tie). Search only compares a garment with products of its own class.
_Avoid_: Category, type, label

**Article type**:
A finer product type from a data source, such as Tshirts or Heels, mapped onto a class.
_Avoid_: Class (for the catalog's type)

**Region**:
The body area a class belongs to: head, upper, lower, full, feet or accessory.
_Avoid_: Zone, slot

### Assigning garments to people

**Claim**:
A person's hold on a pixel of the photo through their person mask. A pixel claimed by exactly one person belongs to that person; a pixel claimed by two or more is contested.
_Avoid_: Own, ownership

**Assigned**:
A garment tied to exactly one person with enough confidence.
_Avoid_: Matched (that means a product was found)

**Unassigned**:
A garment left out of every person's outfit, with a reason: unknown (not clearly one person's) or duplicate (the same person already has that garment).
_Avoid_: Orphan, unowned

### Search and results

**Description**:
A short account of one garment in a fixed order: its specific type, colour, fit and material, written from its crop; a part that cannot be told is left out.
_Avoid_: Caption, tag, attributes (a fixed list of fields)

**Search**:
A request to the shopping search, built from a description and answered with listings.
_Avoid_: Query (that is only the text sent), lookup

**Hunt**:
Something the person has asked the shopper to find for them over time: a title, an optional date, constraints such as budget and occasion, and a status of open or done. One hunt can lead to many searches. A yes to a clash is kept on the hunt, for one piece or search only.
_Avoid_: Open item, task, wishlist (a wishlist holds things already found)

**Listing**:
One shopping result returned by a search, with a title, price, merchant, thumbnail and link. We neither own nor control it.
_Avoid_: Product, item, result

**Catalog product**:
One product returned by the Shopify Global Catalog, with its variants, each with a price, seller and link. We never own or store it: only its ids are kept, and its details are refetched for display.
_Avoid_: Listing (that is a shopping-search result of the older API), item

**Refinement**:
Re-ranking a search's listings by how visually similar their thumbnails are to the garment's crop.
_Avoid_: Filtering (it ranks, it does not only drop), re-retrieval, revision (that searches again)

**Match**:
A listing kept for a garment after refinement, ranked by visual similarity.
_Avoid_: Item, hit (hit is an evaluation measure)

### The wardrobe

**Garment record**:
What the closet keeps about one piece the person photographed: what it is, how it looks, their own answers and the fields they corrected. It is either owned or a candidate they are thinking of buying, and the photo is not needed once it is read. Its wear facts follow from its type and are never stored.
_Avoid_: Garment (that is one piece found in a street photo), item

**Verdict**:
What the closet cleanup advises for an owned garment: stay, adjust or combine, upgrade, or go. It comes with its reason, the person can overrule it, and it is worked out on each read, never stored.
_Avoid_: Score, rating

**Basic**:
A plain garment that fills a role.
_Avoid_: Essential, staple, neutrals (those are colours)

**Role**:
A rule over the garment record that names one basic, such as a white shirt. The person can dismiss it or add it back.
_Avoid_: Slot, category

**Gap**:
A role that no garment with a stay, adjust or combine, or upgrade verdict fills.
_Avoid_: Missing item, recommendation

**Closet**:
All the garment records of one person.
_Avoid_: Wardrobe (that names the feature), inventory

### Talking to the agent

**Conversation**:
One person's exchange with the agent on one channel. A photo sent in a conversation gets an answer in the same conversation.
_Avoid_: Chat, session, thread

**Price band**:
One of three price ranges offered for a garment's listings, cut from the listings' own prices and offered only when prices spread wide.
_Avoid_: Tier, bracket, budget (that is what the person says)

**Correction**:
A person's own words describing a garment we did not find, used as the text of a new search for it.
_Avoid_: Fix, override, feedback

### The shopper

**Profile**:
What the shopper knows about one user and keeps until the user changes or deletes it: gender, sizes, measurements, budget, whether they want the exact item or the same style, their country and currency, and their season and palette, and their confirmed personal style and fragrance preferences. The user edits it in the app (My Profile) or in the chat, and both write the same store.
_Avoid_: Account, user data, memory (that is the conversation's)

**Fact**:
One item of a profile, such as a size for one class or a budget, with when the user last confirmed it.
_Avoid_: Preference, setting, attribute

**Colour study**:
Working out a user's season from one selfie and a few questions, then asking the user to confirm it. A user who says "coloring" means this.
_Avoid_: Colour analysis, coloring (only in the user's words), skin test

**Fragrance quiz**:
A full-screen set of seven questions about scents the shopper likes, desired feeling and impression, wearing occasions, projection, favourites and avoidances. A completed quiz previews fragrance family affinities and sample suggestions.

**Fragrance preferences**:
The confirmed answers and derived olfactory affinities stored as the fragrance fact on My Profile. A retake replaces the fact when confirmed. A shopper can also clear it.

**Stated scent**:
A note the shopper said in the chat that they like or avoid, kept as they said it in "Scents you like" on My Fragrance. A scent said about someone else is never kept.
_Avoid_: Scent preference (that is the quiz's)

**Quiz supersedes stated scents**:
The fragrance quiz and the stated scents never compete: saving the quiz deletes the stated scents, and while a quiz is saved the shopper's taste is read from the quiz alone.

**Olfactory profile**:
The scent characteristics of a particular fragrance identity and concentration supplied by the fragrance catalog, including reported notes, accords, family, and performance estimates where available.

**Accord**:
A perceived scent characteristic such as woody, citrus or smoky. The quiz maps catalog accords and notes to familiar scent choices.

**Measurements**:
A user's body measurements, such as chest, waist, hips and inseam, kept as facts. A user who says "measuring" means taking these, never the colour study.
_Avoid_: Sizing (that is sizes)

**Size**:
The clothing size a user wears in one garment class, such as M in tops, kept as a fact. A class holds one size per notation (letter, number, or waist and length), so M and 42 can both be kept for tops. A size stated in another notation is added beside the stored one; one in the same notation replaces it. A user who says "sizing" means these.
_Avoid_: Measurements (those are the body's)

**Season**:
One of 12 seasonal colour types, such as Soft Autumn, that sums up a user's colouring.
_Avoid_: Colour type, tone

**Palette**:
The named colours that suit a season. It ranks results; it never hides one. The season's neutrals are kept apart from it.
_Avoid_: Colours, swatch (that is how it is shown)

**Neutrals**:
Exactly five neutral colours per season, shown in their own row beside the palette. Like the palette they only rank results; they never filter.
_Avoid_: Basics, base colours

**Gender**:
The gender a user shops for: female, male or non-binary, kept as a fact. It filters catalog searches to the Female or Male department; non-binary, or none saved, applies no filter. A gender stated in a message overrides the profile's for that search. It is saved only from the user's own first-person statement, never for a gift or someone else. Unlike the palette, it hides results.
_Avoid_: Sex, department (that is the catalog's word)

**Profile enrichment**:
Filling the profile while shopping: a search runs as soon as it can, and the app picks at most one missing detail to ask. The country, and the currency of a price cap, come first because the search needs them. Then, only after results and only for the user's own search: the size for the garment's class, a colour or style, a budget. A declined question is not asked again for the same search.
_Avoid_: Onboarding (that is the first-run flow), interview, quiz

**Result reference**:
What a search leaves in its conversation: an id, a title, the query and filters, the catalog's cursor, the catalog product ids with the reasons each matched, and what the search was ranked by. Never a title, price or shop. The chat shows it as a button; the results panel opens it and pages through it without asking the model. It is deleted with its conversation.
_Avoid_: Saved search (that is a hunt), result card, cache

**Fragrance reference**:
What a fragrance search or compare leaves in its conversation: an id, a title, and for each fragrance its 10ML id, name, house, concentration and the app's own reasons and conflicts, and for a search the taste terms used. Never its list of notes, its link or any 10ML text. The results panel looks the notes and the link up when it opens, and shows the 10ML credit. It has no cursor and is deleted with its conversation.
_Avoid_: Result reference (that is for clothes), saved fragrance, favourite

**Onboarding**:
The first-run flow of four steps (gender, sizes, colour, shopping) that a new user sees before the chat. It records `completed` or `skipped` with a time, and the first record wins. A user's `joined_at` is the time the profile was first read or written. Neither is a fact.
_Avoid_: Setup, tour, wizard

**Focus**:
What the shopper is looking at in a conversation right now: the people and garments of the last photo, the ones the user has chosen, and a question waiting for the user's pick. Narrowing and revision work on it.
_Avoid_: Context, selection, state

**Boxed photo**:
A copy of a photo with a numbered box around each person, numbered left to right, shown to the user so both sides mean the same person by "person 2".
_Avoid_: Annotated image, overlay

**Revision**:
Searching again for the garments in focus with what the user just asked to change, such as a lower price or another colour.
_Avoid_: Refine, refinement (that re-ranks by look), re-search

**Intent classifier**:
The port that reads what a user's message means: a yes/no or a pick among a few described options, such as a colour study answer, a currency, cancel, restart, help or forget. It is answered by AI Gateway decision models and returns "unsure" below its thresholds. It informs the Router; it does not route.
_Avoid_: Keyword rules, parser

### The shopper's agents

**Router**:
The agent that reads each message and decides which agent answers it.
_Avoid_: Dispatcher

**Stylist**:
The agent that keeps the profile: it records, confirms and forgets facts.
_Avoid_: Facts agent, profile agent

**Colorist**:
The agent that runs the colour study.
_Avoid_: Colour analyst

**Matcher**:
The agent that finds the people and garments in a photo and describes them.
_Avoid_: Detector, analyser

**Finder**:
The agent that searches for the garments in focus and returns matches.
_Avoid_: Searcher, shopper (that is the whole service)

**Reviser**:
The agent that runs a revision.
_Avoid_: Refiner
