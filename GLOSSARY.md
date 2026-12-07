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
The part of a photo inside one person's box, with its real background, used to describe all of that person's garments in one go. It shows a face, so it never leaves this machine.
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

**Listing**:
One shopping result returned by a search, with a title, price, merchant, thumbnail and link. We neither own nor control it.
_Avoid_: Product, item, result

**Refinement**:
Re-ranking a search's listings by how visually similar their thumbnails are to the garment's crop.
_Avoid_: Filtering (it ranks, it does not only drop), re-retrieval

**Match**:
A listing kept for a garment after refinement, ranked by visual similarity.
_Avoid_: Item, hit (hit is an evaluation measure)

### Talking to the agent

**Conversation**:
One person's thread with the agent on one channel. A photo sent in a conversation gets an answer in the same conversation.
_Avoid_: Chat, session, thread

**Price band**:
One of three price ranges offered for a garment's listings, cut from the listings' own prices and offered only when prices spread wide.
_Avoid_: Tier, bracket, budget (that is what the person says)

**Correction**:
A person's own words describing a garment we did not find, used as the text of a new search for it.
_Avoid_: Fix, override, feedback
