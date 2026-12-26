# Wardrobe: closet cleanup, gaps, outfits, and buy it or leave it

Status: approved 2026-12-25. The owner chose when basics become upgrades, the release order and the shared Add clothes wizard.

Items marked **(call)** were settled by the writer, not by the owner. They are the ones to check.

## Intent

People own clothes they do not wear, and still feel they are missing something. This feature lets a person photograph their clothes once and get four things back:

1. **Closet cleanup.** Each garment gets a verdict: stay, adjust or combine, upgrade, or go.
2. **Gaps.** The basics the closet lacks, such as a white shirt.
3. **Buy it or leave it.** A photo of something they might buy, judged against their closet.
4. **Outfit builder.** Outfits made from what they own.

All four read one thing: a structured record for each garment. One wizard, **Add clothes**, creates those records wherever the person starts from. The photo is not needed afterwards.

It is a set of wizard screens in the style of the existing quizzes. It is not a chat.

## Goals

- A person can triage 40 garments in one sitting, answering two questions per garment through grids, not 80 separate prompts.
- Every verdict shows its reason in plain words, and the person can overrule it.
- Nobody waits for photo processing. Once the photos are uploaded, the person can close the app and come back.
- It works without a colour study or style quiz. Those only improve the tips.
- The rules are deterministic. The same closet and profile always give the same result.

## Non-goals

- Virtual try-on, or generated images of the person or their clothes.
- Resale, donation pick-up or prices.
- Several garments in one photo, mirror selfies, or photos of people wearing the garment.
- Training our own models.
- Reading the size label, or judging fit from a photo. Only the person says whether something fits.
- Chat tools over the closet. They may come later and would read the same records.

## Anti-goals

It has failed, even if it works technically, when:

- it tells someone to discard a garment they wear and like because of its colour;
- it says "buy" to be agreeable;
- it keeps a photo the person did not agree to keep;
- photographing the closet feels like work with nothing at the end.

## What the research supports

| Finding | Source | Effect on the design |
|---|---|---|
| There is no evidence-based list of basics. Editorial lists often repeat the white shirt, plain tee, dark jeans and blazer. | [Who What Wear](https://www.whowhatwear.com/best-wardrobe-basics-according-to-stylists), [Man of Many](https://www.manofmany.com/style/capsule-wardrobe-for-men) | Basics are a short list of roles. The person can dismiss any of them. |
| A capsule can be treated as the smallest set of garments that makes the most outfits. | [Hsiao and Grauman, 2018](https://arxiv.org/abs/1712.02662) (abstract only) | Release 3 ranks gaps by the outfits they unlock. |
| Poor fit is about 28% of disposal reasons across 17 studies, excluding "other". | [Laitala and Klepp, 2022](https://clothingresearch.oslomet.no/2022/10/19/review-of-clothing-disposal-reasons/) | Poor fit means go. |
| About 26% of the average UK wardrobe goes unworn for a year. | [WRAP, reported by ITV](https://itv.com/news/2022-10-07/average-wardrobe-has-31-items-of-unworn-clothing-study-says) | "Do you still wear it?" is the main question. |
| Moderately coordinated colours were rated best, above clashing and fully matched ones (239 online raters, drawn outfits). | [Gray et al., 2014](https://pmc.ncbi.nlm.nih.gov/articles/PMC4102554) | The outfit score rewards moderate contrast. |
| We found no peer-reviewed study that validates seasonal palettes. | Our search, 2026-12-25 | Palette gives tips. It never decides alone. |

Studies of the benefits of capsule wardrobes are small and short. The product must not promise less stress or more creativity.

## Approaches considered

| | How it works | Trade-off |
|---|---|---|
| **A. Background removal + hosted model + rules** (proposed) | A small model, U²-Netp, cuts out the garment on our CPU. Pixel maths reads its colours. One hosted vision model call names its type, pattern and details. Rules do everything else. | Fine garment types, and only the cutout leaves our servers. Adds one model to the API container. |
| **B. Our YOLO segmenter alone** | One model finds and names the garment. | It knows 12 classes, so a white shirt and a tee look the same, which breaks basics and gaps. It was trained on street photos of people. Ultralytics is AGPL. |
| **C. Hosted model alone** | The whole photo goes to the model, which also writes the verdict. | Least to build, but it sends the person's room to a third party, against ADR 0004, and verdicts could not be repeated or explained. |

The owner asked for an architecture that is "not only VLM". In A the model does one thing: it names what is in the picture. Colour, verdicts, gaps, outfits and purchase advice are ordinary code.

A small self-hosted fashion image model could replace the hosted call later. It would sit behind the same port.

## The garment record

This is what we store for each garment:

```json
{
  "id": "0b6f…",
  "schema_version": 1,
  "status": "owned",
  "reading": "ready",
  "kind": { "family": "shirt", "type": "overshirt" },
  "look": {
    "colors": [{ "name": "olive", "lab": [42, -8, 24], "share": 0.92 }],
    "pattern": "plain",
    "details": ["chest pockets", "button front"],
    "material": null
  },
  "owner": {
    "still_wears": { "value": true, "asked_on": "2026-12-25" },
    "fit": { "value": "good", "asked_on": "2026-12-25" },
    "keep_anyway": false
  },
  "corrected": ["kind.type"],
  "cutout": null,
  "created_at": "2026-12-25T18:00:00Z"
}
```

- `status` is owned or candidate. A candidate is a piece they are thinking of buying. It never counts in verdicts, gaps or outfits, and the daily sweep deletes it once it is a day old.
- `reading` is reserved (no photo yet), queued, ready, needs_retake or failed. Only a ready garment counts in verdicts, gaps or outfits.
- `kind.type` comes from our own closed list of about 40 to 60 types. `family` groups them. The list starts from [Fashionpedia](https://fashionpedia.github.io/home/) names, trimmed to what the rules use. If the model cannot tell the type, `type` is null and `family` is still set.
- `look.colors` holds up to three colours, each at least 10% of the garment.
- `look.pattern` is one of: plain, striped, checked, dotted, floral, graphic, other.
- `look.details` uses a closed list. It describes the garment and decides nothing in release 1.
- `look.material` is null unless it is clearly visible. It is only used for tips and for the person's stated avoids.
- `owner` is written only by the person. `still_wears` is true, false or null. `fit` is good, poor or null.
- `corrected` lists the fields the person fixed. A later model run never overwrites them.
- `cutout` is the private Blob path, or null.

**Worked out on each read, never stored:** the verdict, palette match, style match, whether it is a basic, and the wear facts below. A new colour study or a better rule then updates the whole closet by itself.

### Wear facts

A table in code maps each type to:

- `covers`: torso, legs, feet, head or accessory. A dress covers torso and legs.
- `layers`: base, mid or outer, and possibly more than one.
- `formality`: a range from 1 (sport) to 5 (formal).
- `warmth`: 1 to 3.

These are defaults for the type, not a reading of the photo.

## One way in: the Add clothes wizard

Every feature fills the closet through the same wizard. There is one set of screens, one set of routes and one record.

```mermaid
flowchart LR
    cleanup([Closet cleanup]) --> upload
    closet([My closet]) --> upload
    builder([Outfit builder]) --> upload
    subgraph add [Add clothes]
        direction LR
        upload[Upload] --> worn[Still wear?] --> fits[Fits?] --> pictures[Pictures] --> check[Check]
    end
    check -->|from cleanup| reveal([Reveal])
    check -->|from My closet| back([My closet])
    check -->|from the builder| outfits([Outfits])
```

It returns the person to where they came from. It handles one garment or forty.

1. **Upload.** Up to 40 photos per session, 200 garments per closet **(call)**. The first time, a short intro explains how to take the photos and what we keep: "We keep a written description of each garment. We delete your photos unless you ask us to keep them." Photo advice: one garment per photo, laid flat on a plain surface whose colour differs from the garment. Flat is recommended over a hanger, which tends to stay in the cutout; hanger photos are still accepted. The app must stay open until the upload itself finishes, and the screen says so. After that it says: "All uploaded. You can close this, and we'll have your closet ready shortly."
2. **Still wear?** A grid of the photos just taken, shown from the device, so it never waits for processing: "Tap everything you still wear." A "These are new" button answers yes for all of them. Continuing with nothing selected asks for confirmation, since it is probably a mistake.
3. **Fits?** "Tap anything that doesn't fit well." Untouched garments count as a good fit.
4. **Pictures.** The consent question, asked only until it has been answered once.
5. **Check.** What we found, each with its type and main colour. A tap opens a small editor for type, colour and pattern. Failed photos show a reason and a retake button. Garments still being read show as "Working on it" and fill in as they finish. The person can go on with the ones that are ready.

**Coming back later.** The Closet entry in the navigation shows a mark when garments are ready to check. There is no email or push message in this release **(call)**. Someone who left before answering the two questions gets them on their return, with the cutouts in place of their photos, or a plain card if they refused pictures.

Leaving midway is safe. Coming back resumes at the first step with missing answers.

**Adding pieces later** uses the same wizard, from My closet or any result screen. It shows only the new garments, and never repeats questions for the ones already there.

**Starting from an empty closet:** the cleanup opens the wizard straight away. The outfit builder does the same when the closet cannot make an outfit yet, and otherwise offers "Add clothes" beside the results.

## Release 1: Add clothes, closet cleanup and simple gaps

The cleanup is the wizard followed by the **reveal**: garments grouped by verdict, then the gaps. Each garment shows its reason and a "Keep anyway" button. When the closet already has garments, the cleanup goes straight to the reveal and offers to add more, or to ask the two questions again.

```mermaid
flowchart TD
    start([Open Closet cleanup]) --> has{"Garments in the closet?"}
    has -->|no| add[["Add clothes wizard"]]
    has -->|yes| open{"Any unanswered questions?"}
    open -->|yes| add
    open -->|no| keep
    add --> keep{"Keep anyway?"}

    subgraph verdict ["Verdict, for each garment"]
        keep -->|no| fit{"Fits well?"}
        fit -->|yes| basic{"A basic?"}
        basic -->|yes| bworn{"Still wear it?"}
        bworn -->|no| ideal{"Ideal shade and style?"}
        basic -->|no| worn{"Still wear it?"}
        worn -->|yes| offw{"Off palette or avoided?"}
        worn -->|no| offn{"Off palette or avoided?"}
    end

    keep -->|yes| stay([Stay])
    fit -->|no| go([Go])
    bworn -->|yes| stay
    ideal -->|no| upgrade([Upgrade])
    ideal -->|yes| combine(["Adjust or combine"])
    offw -->|no| stay
    offw -->|yes| combine
    offn -->|no| combine
    offn -->|yes| go

    stay --> gaps["Find gaps: roles nothing fills"]
    combine --> gaps
    upgrade --> gaps
    go --> gaps
    gaps --> reveal(["Reveal: verdicts, reasons and gaps"])
    reveal -->|Keep anyway| keep
    reveal -->|Add more| add
    reveal --> closet([My closet])
```

A sketch of the reveal screen:

```
 Your closet · 24 pieces
 ┌ Stay 13 ┐ ┌ Adjust or combine 4 ┐ ┌ Upgrade 2 ┐ ┌ Go 5 ┐

 Go
 [cutout]  Grey blazer
           It doesn't fit well.                 [Keep anyway]

 Missing
 ○ White shirt      You have no plain white shirt.   [I don't need this]
```

### Verdicts

The first matching row wins.

| # | Condition | Verdict |
|---|---|---|
| 1 | `keep_anyway` is true | Stay |
| 2 | Fit is poor | Go |
| 3 | A basic, still worn | Stay. If it is not ideal, add a tip for next time: "Next time, try ivory." |
| 4 | A basic, not worn, and not ideal | Upgrade: keep it until a better one replaces it |
| 5 | Still worn, and not off | Stay |
| 6 | Still worn, and off | Adjust or combine |
| 7 | Not worn, and not off | Adjust or combine |
| 8 | Not worn, and off | Go |

A garment has **no verdict yet** while either question is unanswered. The wizard requires both answers. A garment added later from My closet asks them too. Until then it shows as "Two quick questions", and it fills no role.

**Off** means either of these is known:

- its main colour clashes with the person's saved season, for a garment worn near the face (one that covers the torso);
- it shows a colour or material on the "avoid" list of their style quiz, which has no garment details in it. Avoided silhouettes and aesthetics are ignored, because a photo of a garment lying flat does not show them.

**Clash** needs its own check **(call)**. The existing `palette_fit` was made for ranking shop results. It calls black, white, grey and navy a clash for most seasons, which is too strict here. In the closet, neutrals (black, white, ivory, grey, navy, denim, beige and brown) never make a garment off. Other colours clash only when they are clearly far from every palette shade, with a margin for phone lighting.

**Not ideal** applies only to basics. A basic is not ideal when it is off, or when it covers the torso and its colour is not among the palette colours or neutrals of the person's season. The neutral exemption does not apply here, so a pure white shirt is not ideal for a Warm Autumn. That only matters once they stop wearing it: the owner chose that a basic someone still wears always stays.

A missing profile, or something we cannot tell, is never "off" or "not ideal". Without a colour study and style quiz, only poor fit can send a garment to "go". That is deliberate.

A mismatch with a style archetype alone is not "off" **(call)**. Archetypes describe leanings, and the evidence in one photo is thin.

**Adjust or combine** always carries one tip. It names a garment from their own closet that works with it. Two pieces of clothing work together when they cover torso and legs, or one adds a layer the other lacks on the torso. A dress or jumpsuit covers both, so it only gains a layer. A shoe or accessory goes with clothing by this table ([research](../../research/shoe-and-accessory-pairing.md)):

| Item | Goes with |
|---|---|
| loafers, derby shoes, boots, ankle boots, heels, flats | anything covering the legs |
| sneakers, sandals | anything covering the legs except trousers |
| belt | jeans, trousers, chinos, cargo trousers, shorts, skirt, dress, jumpsuit |
| tie | shirt, denim shirt |
| scarf, gloves, hat | coats, and jackets except the waistcoat |
| cap | tops, knitwear, jackets, coats |
| bag | anything covering the torso or legs |

Shoes and accessories never pair with each other. In every case the formality ranges overlap and at most one is patterned. A tip names clothing first, then shoes, then accessories. If the garment is off palette, the tip prefers wearing it away from the face, or beside a palette colour. If nothing pairs, the tip says so plainly.

### Basics and gaps

A **role** is a rule over the record. A garment is a **basic** when it is plain and fills a role. A **gap** is a role that no staying, combining or upgrade garment fills.

First set of roles **(call)**:

| Role | Shown to |
|---|---|
| White shirt | everyone |
| Plain tee in a neutral | everyone |
| Plain knit | everyone |
| Dark jeans | everyone |
| Neutral trousers | everyone |
| Blazer or tailored jacket | everyone |
| Coat or weatherproof jacket | everyone |
| Clean, plain sneakers | everyone |
| Smart shoes | everyone |
| Simple dress or skirt | see below |

- "White shirt" accepts any near-white, so ivory counts. When the person has a season, the gap suggests the near-white from their palette.
- The dress or skirt role shows when the saved gender is female or non-binary. Anyone can add or remove a role in My closet **(call)**.
- A garment kept with "Keep anyway" although it does not fit does not fill its role, since the person still cannot wear it.
- "I don't need this" hides a role for good. My closet has a way to bring it back.
- A basic that does not fit goes, and so leaves a gap. The gap then says "yours doesn't fit any more".
- Show at most three gaps at the reveal, in table order. "See all" shows the rest.

### Pictures and consent

- The original photo is deleted as soon as it has been read, refused or has failed for good. It is kept in private storage only while it waits.
- If the answer is no, cutouts are deleted at once and none are saved for photos still being read. If the person leaves before answering, the daily sweep removes cutouts once they are a day old, so within two days.
- The wizard asks: "Keep the pictures of your clothes? They make outfits easier to see. You can delete them any time." Both answers look the same, and nothing is preselected. Skipping means no.
- Consent is stored with its date and the version of its wording. With consent, cutouts stay until the person withdraws it, deletes the garment or says "forget me".
- Without a picture, a garment shows as an outline icon for its type, tinted with its main colour.

Consent ships in release 1 even though the outfit builder comes last. Otherwise everyone would have to photograph their closet twice.

### My closet

A page at `/closet` lists the garments with their verdicts. It allows adding, editing, answering again and deleting one garment, dismissing or restoring gaps, and turning the pictures off, which deletes them. The app navigation gains a "Closet" entry while the feature is on.

## Release 2: buy it or leave it

The person photographs one garment in a shop, or uploads a product picture. It goes through the same Upload and Check steps as any closet garment. We then ask one question: "Have you tried it on?" (fits well, doesn't fit, not yet).

The first matching row wins:

| # | Condition | Answer |
|---|---|---|
| 1 | It doesn't fit | Leave it |
| 2 | It shows something on their style quiz "avoid" list | Leave it |
| 3 | It would replace an upgrade candidate: same role, and itself ideal | Buy it |
| 4 | They already have a near copy that fits: same type, same pattern, close colour | Leave it, and show the copy |
| 5 | It fills a gap | Buy it |
| 6 | It goes with at least three garments they still wear **(call)** | Buy it |
| 7 | Anything else | Leave it |

- The answer always shows its main reason and up to three garments it goes with. "Goes with" is the pairing rule behind the release 1 tips.
- Off palette is mentioned as a tip. It never decides the answer.
- "Not yet" adds "if it fits" to a "buy it".
- **"I bought it" adds the piece to the closet** by turning the candidate into an owned garment, without a second photo. It counts as still worn. If they had not tried it on, we ask whether it fits. If it replaces an upgrade candidate, we ask whether to remove the old one.
- "Not now" deletes the record and the picture. After "I bought it", the picture follows the picture consent, which is asked then if it never was.
- A piece bought elsewhere, without asking first, is added through Add clothes.
- It never mentions price or value for money, because we do not know the price.
- With fewer than 10 garments in the closet **(call)**, it says it does not know the closet well enough, and opens Add clothes.
- The answer does not depend on where the garment is sold. We earn nothing that could sway it, and the rules must stay that way.

**Shopping for gaps** also arrives here. A gap or an upgrade gets a "Find one" button, which opens the chat with a ready-written search, such as "Find me an ivory shirt". The existing Finder does the rest, and only while catalog search is on.

## Release 3: outfit builder

The person picks a starting garment, or an occasion (everyday, work, evening), and sees up to six outfits.

**A valid outfit**
- covers torso, legs and feet, with at most one outer layer and one accessory of each kind;
- has a formality level that every piece shares;
- has pieces within one warmth step of each other, not counting shoes and accessories;
- uses only garments that fit and are not "go".

**Its score** adds:
- colour: best with one or two non-neutral hues alongside neutrals; lower when everything is the same colour, or when there are three or more hues;
- pattern: at most one bold pattern;
- palette: a bonus for a palette colour near the face;
- a bonus for using an "adjust or combine" garment, since the builder exists to rescue those.

Results are varied, so no garment other than the starting one appears in more than half of them. Each outfit has a one-line reason, and can be saved, dismissed, or have one piece swapped. Without shoes in the closet, the builder shows outfits without them and says so.

**Gaps and buying advice improve.** Each open role is tried as an imaginary garment, and gaps are ranked by how many new valid outfits it would add: "A white shirt would give you 9 more outfits." The count comes from the same code and is never estimated. "Buy it or leave it" then switches row 6 from counting garments to counting new outfits, and shows up to three of them.

## How it is built

### Reading the photos in the background

```mermaid
sequenceDiagram
    actor P as Person
    participant W as Web app
    participant A as API
    participant B as Private Blob
    participant Q as Vercel Queue
    P->>W: I want to add 24 photos
    W->>A: Reserve 24 garments for this person
    A-->>P: Garment ids and upload paths, chosen by the server
    P->>W: Upload link for this path?
    W->>A: Is it reserved by this person, with no photo yet?
    W-->>P: Link for that one path, valid 2 minutes
    P->>B: Upload the photo
    P->>W: These garment ids are uploaded
    W->>A: Mark them queued, if they are this person's
    W->>Q: One message per garment, holding only its id
    W-->>P: All uploaded, you can close this
    Note over P,W: The person answers the questions, or leaves
    Q->>W: Deliver a message to a private route
    W->>A: Read this garment
    A->>B: Fetch the photo
    A->>A: Read it (below)
    A->>B: Save the cutout, delete the photo
    A-->>W: Done, or try again
    W-->>Q: Acknowledge, or retry later
    P->>W: Come back, and check what was found
```

**Reading one photo**

```mermaid
flowchart TD
    read["1. Fetch the photo, fix rotation, shrink"] --> person{"2. Face or bare skin?"}
    person -->|yes| retake["needs_retake, with the reason"]
    person -->|no| cut["3. U²-Netp cutout"]
    cut --> cover{"Covers 5% to 95% of the photo?"}
    cover -->|no| retake
    cover -->|yes| colours["4. Colours from the garment's pixels"]
    colours --> model["5. Cutout on plain grey to the hosted model: type, pattern, details, material"]
    model --> store["6. Save the cutout and the record: ready"]
    store --> remove["Delete the original photo"]
    retake --> remove
    read -.->|temporary failure| again{"Tried 4 times?"}
    cut -.->|temporary failure| again
    again -->|no| later["Keep the photo, retry later"]
    again -->|yes| failed["failed"]
    failed --> remove
```

**Why a queue.** The API container stops when it is idle, so work started after a response could be lost.

| Option | Verdict |
|---|---|
| [Vercel Queues](https://vercel.com/docs/queues) (proposed) | Keeps each job until it is done, retries it, and wakes the container. No new provider. Its trigger setting is still named "experimental" and "v2beta". |
| A background task inside the API | No new parts, but jobs are lost when the container stops. |
| Vercel Workflow | Made for long jobs with many steps. Each photo is one short step. |
| The daily cron job | Too slow. |

- One message is one photo, so one bad photo never blocks the rest.
- A message can arrive twice. Reading is safe to repeat: a garment that is no longer queued is skipped.
- Messages hold the garment id only: no account id, no file path and no picture.
- The queue calls a private route in the web app, which calls an internal API route with a server secret, as the daily purge does.
- A setting caps how many photos are read at once across everyone. It starts at three **(call)**, an estimate to revisit once we have measured. Each container reads one at a time, to cap memory.
- A garment still queued after 15 minutes shows "Try again", which sends a new message **(call)**. This also covers a message that was never sent.
- Because a retry needs the photo, the original now lives until it has been read, refused or has failed for good. That is usually minutes. The daily sweep removes any older than a day and marks its garment failed.
- Closing the account, deleting a garment or "forget me" while photos are queued deletes the photos and rows at once. A message that arrives later finds nothing and ends. A reading already under way checks the garment still exists before it saves anything.
- Step 2 reuses both MediaPipe models from the colour study: the face finder, and the segmenter's skin classes for headless mirror photos. A small hand holding a hanger is allowed. This is a strong filter but not a guarantee, and the ADR and privacy page must say so. A face printed on a tee may be refused, so the person can answer "It's a print" and take the photo again without that check.
- Step 5 uses structured output with closed lists. Anything outside the lists becomes null. It asks for zero data retention, as ADR 0010 does. If the model still fails on the last try, the garment is saved as ready with its colour, and the person picks the type.
- Locally and in tests, an in-process queue behind the same port replaces Vercel's.

**"Buy it or leave it" does not use the queue.** Someone in a shop wants one answer now, so that single photo is read during the request, by the same code.

### Upload links and ownership

All users share one private Blob store. They are separated by path, so the path checks are the security boundary.

The selfie upload was reviewed on 2026-12-25 as the model for this one. Its links are safe against writing to another person's folder: the route checks the path against the signed-in user, and the link is signed for one exact path, for writing only, without overwriting, for images up to 10 MB, for two minutes. The secret signing key never reaches the browser. The API checks the owner again, from the verified session token, before it reads or deletes. Two things are not good enough to copy: the browser picks the file name, and nothing limits how many links a person can ask for.

**Rules for the closet**

1. **The server chooses every path.** The API reserves garments first and returns `closet-uploads/{user_key}/{garment_id}`. The key is the anonymised form of the account id, taken from the verified session and never from the request. The account id itself is never stored in the database, so the background job could not use it.
2. **A link needs a reservation.** The web app signs a link only when the API confirms that the exact path is reserved by this person and has no photo yet. The session, daily and closet limits are enforced when reserving, so they also cap links.
3. **Links stay as narrow as the selfie's:** one path, write only, no overwrite, images only, 10 MB, two minutes.
4. **Later requests carry garment ids, never paths.** The API finds the path in its own row, and every query filters by the signed-in person. Someone else's garment answers 404, the same as one that does not exist.
5. **The background job trusts only the row.** A message holds a garment id. The path and owner come from the database, and the owner in the path is checked again before reading or deleting.
6. **Uploads and cutouts live apart.** Cutouts go to `closet/{user_key}/{garment_id}`, which only the API writes. No link is ever issued for that prefix, nor can a selfie link write to either.
7. **Pictures are fetched by garment id** through a signed-in route that checks ownership and is not cached by shared caches. Blob addresses are never sent to the browser.
8. **The bytes decide what a file is.** The API decodes it as an image within the size and pixel limits, whatever type the upload claimed.
9. **The internal reading route has its own secret,** separate from the cron secret.
10. Reservations without a photo are removed by the daily sweep. So is anything under `closet-uploads/` without a matching row, which covers a link used just after "forget me".

### Reused

- The presigned Blob upload, its size and type limits, and the daily sweep (`apps/web/lib/selfie.ts`, `blob_inbox.py`, `purge.py`).
- `srgb_to_lab` and the palette shades.
- The avoid list and vocabulary from the style quiz. Direct clothing preferences and the shopping department were removed on 2026-12-21 (ADR 0020), so neither is used.
- The quiz screens' motion, progress and selection patterns.

### New

- `domain/closet.py`: the record and the type table.
- `domain/closet_rules.py`: verdicts, roles, gaps and pairing tips. Pure functions, with no input or output.
- Ports for the cutout, the garment reader, the reading queue, the closet store and closet pictures, with in-memory fakes as the other ports have.
- An ONNX cutout adapter. It uses `onnxruntime` directly, since `rembg` brings many dependencies and the shopper image leaves PyTorch out.
- Tables, in a new migration: `closet_garments` (one row per garment, record as JSON) and `closet_settings` (consent and dismissed roles). The closet does not live inside the profile, which is read on every chat turn.
- A Vercel Queue topic with its private route in the web app, and the internal API route it calls.
- Routes under `/v1/closet`, with signed-in web proxies, and pages under `/closet`.
- A `closet_enabled` setting, off by default, and a list of account ids that have it while it is off for everyone else. Both also control the navigation entry.

### Privacy work, part of release 1

- "Forget me" deletes garments, settings, cutouts and any waiting uploads, and its wording says so.
- The daily purge removes originals older than a day and cutouts without consent.
- The privacy page describes the closet record, the pictures, the consent and the model call.
- A new ADR records that garment photos pass through private Blob, that cutouts are kept only with consent, and that the written record is kept until deleted. It narrows ADR 0004.
- Garment records, colours and answers never go into logs or traces.

### Errors the person can meet

| Situation | What they see |
|---|---|
| Face or person in the photo | "Photograph the garment on its own." |
| Garment and background too alike | "Try a surface in a different colour." |
| Unreadable or too large | "We couldn't open this photo." |
| Model unavailable | The garment appears with "What is this?" and a type picker. |
| Daily limit reached | "That's enough for today. Your closet is saved." |

The daily limit is 100 photos per person **(call)**.

## How we know it works

**Before building the screens,** a short check settles the main risks:

1. U²-Netp runs in the shopper container: memory, time per photo and cold start.
2. `onnxruntime` has wheels for the image's Python 3.14.
3. Vercel Queues is available on our plan, works with our web and container services, can cap how many run at once, and costs little per photo. If it does not fit, choose another queue behind the same port.
4. The licence covers both the model code and its trained weights, including any limits from the training data. Checked on 2026-12-25: ISNet was rejected. The owner accepted U²-Netp, whose authors release it under Apache 2.0 but whose training images come from ImageNet, which restricts its own images to non-commercial use. See [the checks](../../research/closet-reading-checks.md).

**A test set** of about 60 photos: 50 from the [Clothing dataset](https://github.com/alexeygrigorev/clothing-dataset) (CC0), and 10 taken by the owner, mostly flat with a few on hangers. Labels are made by hand. The photos stay outside the repository and are never used for training.

Targets before turning it on in production **(call)**:

| Measure | Target |
|---|---|
| Usable cutout, including no visible hanger | 90% |
| Right family | 90% |
| Right type | 75% |
| Right main colour name | 85% |
| Reading time per photo, median | under 6 seconds |
| A 40-photo batch, from last upload to all ready | under 5 minutes |

**Tests in code:** every row of both decision tables; missing profile; no answers; every role; pairing tips; deletion in every failure path; a message delivered twice, late or after "forget me"; retries running out; consent refused, granted and withdrawn; forget me; and one person never reaching another's closet.

**Ownership tests**, with two accounts, each expecting a refusal and no change to the other's files:

- asking for a link to the other's path, a path with `..`, an encoded slash, a different letter case, an extra folder, the cutout prefix or the selfie prefix;
- asking for a link to a reserved garment that is not theirs, already has a photo, or was deleted;
- marking, reading, editing, retrying, deleting or viewing the picture of the other's garment id;
- calling the internal route without its secret, or with the cron secret.

**On staging, against the real Blob store,** since our own tests cannot prove Vercel enforces the signature: change the path in a valid link, reuse it after upload, use it after it expires, send a file that is too large or of another type, and use it to read or delete. All must fail. This must pass before the feature is on in production.

**Rollout:** staging first, then the owner's own closet in production, then everyone. The landing page in PR #128, not yet merged, lists "Closet cleanup" under "Next". It moves out only once the feature is on for everyone.

## Order

1. Release 1: the Add clothes wizard, closet cleanup, simple gaps, picture consent, My closet.
2. Release 2: buy it or leave it, adding what they buy, and shopping for gaps.
3. Release 3: outfit builder, ranked gaps, and outfit counts in the buying advice.

Each release gets its own plan and can ship alone. Release 1 is specified in full here. Releases 2 and 3 are specified enough to protect the record's shape, and their scoring weights are left to their own plans.

## Left to the builder

The exact type list and its wear facts, colour naming and distance thresholds, component structure, animation, and copy beyond the lines quoted here.
