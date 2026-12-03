# Garment attributes (colour, pattern, sleeve, neck, length): design

Bead: coolhunter-vision-00j. Notion plan (by title): "Coolhunter — upload a picture of an outfit and pull matching looks
from stores": "classify category and multi-label attributes such as color, pattern, fit, length, material, and sleeve
type", kept as a separate multi-label target, not folded into the segmentation classes. This is similarity search plus
per-garment labels; there is no generation step. Phase 1 (this document) sources and measures the labels; no model is
trained or run. Numbers: `ml/experiments/attributes/results/label-stats.md`.

## Intent

Attach a few attribute values to every garment the segmenter returns (navy, striped, long sleeves, ...), so the
response can say what it saw and later filter or re-rank catalog items. The labels come from the Myntra style JSONs; street
photos have none (OCEANS gives category, brand and the odd colour hashtag), so street quality is only spot-checked by hand.

## Goals / non-goals

Goals: a documented label set per attribute and class, a leak-free split, a fixed evaluation (macro-F1 against a
majority baseline, an abstain rate at a threshold fixed in advance), a street spot-check, a schema slot.

Non-goals: brand; the exact product; material or fabric from photos (cotton vs blended vs polyester is not visible in a
street crop, and the data cannot support it, see below); fit of tops; occasion, season, usage; training on street photos.

## Data facts (all 44,446 style JSONs, 31,135 in our 12 classes)

- `baseColour` is present on 99.98% of our items (6 'NA'), 46 raw values. Every other attribute is sparse and
  class-specific: Pattern 14,430 items, Sleeve Length 11,804, Fit 10,085, Neck 8,217, Collar 3,010, Length 2,892,
  Fabric 13,044, Material 4,575 (key counts over our classes).
- Shirts carry `Collar` and no `Neck`; T-shirts and tops carry `Neck`. Fit exists only on Shirts and T-shirts among tops.
- No street labels. OCEANS street garments cover footwear, pants, top, outer, headwear, sunglasses, bag, belt only: no
  dress, skirt, shorts or scarf/tie, so attributes of those classes can only be measured on the catalog.

## Findings (from label-stats.md)

- Near-constant or wrong raw values: outer `Length` is 'Crop' on 170 of 171 jackets (incl. padded vests and thermal
  jackets: a default, not a fact); top `Length` is 'Regular' on 99.6%; footwear `Fit` is 'Skinny Fit' on 91 heels,
  sandals and flats; top `Fit` is 'Regular Fit' on 86%; bag `Pattern` is 'Self Design' on 71% of labelled bags;
  sunglasses `Lens Colour` is 'Clear' on 63%, including brown and aviator sunglasses. All are dropped (my call).
- Kept attributes are imbalanced: pattern is 'solid' on 89.5% of labelled outer and 86.0% of pants; pants fit is
  'slim' on 85.1% (697 slim, 108 regular, 14 loose; 96 test labels). Fit is therefore kept in the labels file but is not
  a v1 target (my call; revisit with another catalog).
- Neck on tops partly restates the article type: 'collar' (4,436) is mostly shirts (Collar fallback) and polo T-shirts.
  It is still visible in a crop, so it stays.
- Length (dress 243, skirt 65 labelled) has very small held-out sets: skirt val 5 and test 4. Length is scored pooled over
  dress and skirt (test 68) and per class only with n shown (my call). No street check is possible for it.
- Group-hash splitting is lumpy on small classes: outer test 26 of 310 (8%), scarf/tie test 132 of 510 (26%), skirt val 8.
  The largest groups hold 179 and 132 items ('catwalk women heels', 'mark taylor men striped shirt'); 13,234 of 18,998
  groups are single items. Accepted for v1; stratify groups by class if a small class needs a stable test set.
- Colour families are reasonably balanced: the majority family per class is 17% (top, blue) to 40% (belt, black).
  `multi` is 0.5%. For sunglasses `baseColour` is the frame colour (my reading; not verified).

## Scope v1 and applicability (my calls, from coverage and street visibility)

| attribute | values | applies to | labelled items (coverage) | majority share |
|---|---|---|---|---|
| colour | 15 families | all 12 classes | 31,129 (99.98%) | 17% (top) to 40% (belt) |
| pattern | solid, striped, checked, printed, other | top, outer, dress, pants, shorts, skirt | 13,067 (top 87%, pants 34%) | top 44%, pants 86%, outer 90% |
| sleeve_length | sleeveless, short, three_quarter, long | top, outer, dress | 11,803 (top 88%, dress 47%) | top 67% |
| neck | round, v, collar, high, bare_shoulder, other | top, dress | 11,135 (top 84%, dress 84%) | top 51% |
| length | mini, knee, midi, maxi | dress, skirt | 308 (51 to 52%) | dress 50% |
| fit (not a v1 target) | slim, regular, loose | pants | 819 (43%) | 85% |

Order of work: colour first (dense, visible, useful for matching), then pattern, sleeve length, neck, length.
Dropped: material and fabric (not visible, 'Blended' and 'Synthetic' are not visual classes); fit outside pants;
length outside dress and skirt; pattern on bag, footwear, belt, headwear, scarf/tie (sparse or vague values);
occasion, lens colour, waist rise, ankle height, type (out of scope or unreliable; coverage in label-stats.md).

## Label normalisation (code: `ml/experiments/attributes/attribute_labels.py`)

- 'NA', blank, 'N/A', '-' and missing are unlabelled (None), never a class. A raw value not in a table is also None and
  is listed in the report (none on the current data). Matching ignores case and outer spaces.
- Colour, 46 raw values to 15 families: black; white (+ off white, cream); grey (+ charcoal, grey melange); navy (kept
  apart from blue, my call: common and visibly different); blue (+ teal, turquoise); green (+ olive, sea, lime,
  fluorescent); red (+ maroon, burgundy); pink (+ magenta, rose, peach); purple (+ lavender, mauve); yellow (+ mustard);
  orange (+ rust); brown (+ tan, taupe, coffee, mushroom); beige (+ khaki, skin, nude); metallic (gold, silver, bronze,
  copper, steel, metallic); multi.
- Pattern: solid, striped, checked, printed; self design, woven design, embellished, embroidered, washed, colourblocked,
  dyed, textured, perforations become 'other'. Sleeve: 'No Sleeves' = 'Sleeveless'. Neck: round (+ scoop, henley); v;
  collar (polo, shirt, mandarin and every shirt `Collar` value); high (high, cowl, mock); bare_shoulder (strapless,
  off-shoulder, straps, halter, one shoulder); other (boat, square, tie-up, keyhole, hood). `Neck` first, `Collar` as
  fallback. Fit: slim (+ skinny, super skinny, tight, tapered); regular (+ straight, bootcut, tailored); loose (+ relaxed).
  Length: mini (+ above knee), knee, midi, maxi (+ ankle length).
- A raw value on a class where the attribute does not apply is dropped (counted in the report).

## Split

By product identity, not by row: group key = article type + product name in lower case with colour words removed, so
colour variants of one design ('Turtle Check Men Navy Blue Shirt', '... White Shirt') share a group. Each group goes to
train/val/test by `sha1("attributes-v1:" + key)` against 70/15/15. Result: 18,998 groups; train 31,080 items, val 6,405,
test 6,961; no group spans two splits. Prompt wording, probe regularisation and thresholds are chosen on val; test is
scored once per approach; nothing is tuned on test.

## Approaches to compare (later phases)

A. Zero-shot FashionCLIP: one text prompt per value ("a photo of a navy garment", class-aware wording), prompts fixed on
   val. No training, so it carries no Myntra-derivative question for the model weights.
B. Linear probe (logistic regression, one per attribute and class) on the cached DINOv2 and FashionCLIP catalog
   embeddings from the embedder evaluation; no new embedding pass.
C. A small fine-tuned head (EfficientNet or ViT, multi-task vs dedicated) only if A and B both fall short on val.

Catalog images are clean product shots; street crops are not. Train and score on catalog crops, then spot-check on
street.

## Metrics

Per attribute and class on test: macro-F1 over the values present, accuracy, n; the majority-class baseline is always
reported next to it. Abstain: a value is 'unknown' when its top probability is below `UNKNOWN_BELOW = 0.5`, fixed now for
every attribute and approach (my call); report the unknown rate and macro-F1 on the answered items, and also macro-F1 with
no abstention so the threshold cannot hide a weaker model. Length is pooled over dress and skirt.

## Street-domain check

About 40 judged test garments of the street test set (bead 2rz, masked crops). The owner sees each crop alone, without any
prediction, and picks a colour family (or 'can't tell') and, for top, outer and pants, a pattern; for tops also sleeve
length and neck. Then the predictions of each approach are compared: counts correct / wrong / unknown per attribute (40
items is too few for F1). Fixed sample, evaluated once, nothing tuned on it; the photos stay local (OCEANS licence).

## Response schema (addition)

Each garment in `just embedder-match` (plain and `--outfit`, see `ml/experiments/embedder_eval/README.md`) gains:

```
"attributes": {"colour": {"value": "navy", "confidence": 0.81},
               "pattern": {"value": "unknown", "confidence": 0.42}, ...}
```

Only attributes that apply to the garment's class appear (a shoe has colour only). `value` is one of the normalised
values above, or `"unknown"` when `confidence` < `UNKNOWN_BELOW`; `confidence` is the top value's probability. Retrieval
and `association` are unchanged.

## Licence

The Myntra data licence is unverified (bead e0y; a mirror says MIT, secondhand). Labels derived from it and any classifier
trained on them (approaches B and C) raise a derivative-work question. Until e0y is resolved, use the labels for
evaluation only and keep labels.jsonl under `ml/datasets/` (gitignored); the committed report holds counts only.
