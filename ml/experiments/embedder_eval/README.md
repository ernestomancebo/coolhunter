# Embedder evaluation

Which image embedder should retrieve catalog items for a garment cut from a street photo? Three candidates
(`fashionclip`, `dinov2`, `openclip`) are compared against the Myntra fashion-product-images catalog (about
44k items, mapped into our 12 classes).

## What it measures

- **A1, type agreement.** ModaNet validation garments are cut out with their ground-truth masks in two styles
  (`masked`: background greyed; `rect`: padded box) and searched in the whole catalog. The headline figure is the
  share of the top-k (k = 1, 5, 10) whose class matches the query, with no class filter (`A1 type@5 masked`).
  With the class filter the share is 1.0 by construction, so those figures are reported only as
  `... (filtered)`.
- **A2, perturbation test.** Catalog images are perturbed (seeded) and searched; the share of neighbours (the
  item's own row removed) with the same article type and the same colour is reported (`A2 type@k`, `A2 colour@k`).
- **B, blind outfit sheets.** Street photos are cut with our segmenter; for each detected garment (one slot per
  class, the highest-confidence instance) every embedder returns its nearest catalog item of that class. One sheet
  per (photo, embedder) shows the photo and the retrieved items; embedders are shuffled behind letters. You rate
  the sheets by hand and the key reveals the embedder only at scoring.

Crops too small or empty are counted as skipped and never embedded. All seeds default to 0.

## Commands

```
just embedder-eval-a                      # all three embedders on the full catalog (long: embeds ~44k images each)
just embedder-eval-a --models dinov2 --limit-catalog 300 --per-class 3 --perturb-n 30 --device cpu \
    --cache-dir /tmp/embedder-eval-smoke/cache --out /tmp/embedder-eval-smoke/a.md    # smoke run
just embedder-eval-sheets --limit 20      # sheets for 20 street photos (needs runs/vast-full-shoes-2/best.pt)
just embedder-eval-score --judgments ml/datasets/embedder-eval-sheets/judgments.csv \
    --key ml/datasets/embedder-eval-sheets/key.json
```

The first run reads the catalog (about 2.5 minutes to verify every image header) and caches it as
`catalog.json` in the cache directory; pass `--refresh-catalog` to read it again. Embeddings are cached per model
in the same directory, one file pair per model and row selection (named by row count and an id digest), so a
smoke run with `--limit-catalog` no longer overwrites a full index and needs no separate `--cache-dir`.

`sheets` takes `--segmenter` (default `runs/vast-full-shoes-2/best.pt`; a missing file is an error),
`--photos-dir`, `--subset single|multi|all` (default `single`, read from `people.jsonl` next to the
photos; a snap missing from it is an error), `--people`, `--modanet-photos N` (extra ModaNet validation photos), `--style masked|rect`, `--models`,
`--seed` and `--out`.

## Matching one photo

```
just embedder-match --photo path/to/photo.jpg [--k 5] [--model rrf|dinov2|fashionclip|openclip]
```

Prints JSON: per detected garment (one per class) its class, segmenter score, box and ranked catalog items of that
class. The default `--model rrf` (`--models` is an accepted alias) fuses the class-filtered top 50 of dinov2 and
fashionclip; each item's `score` is the fused score and `ranks` holds its 1-based rank in each model's list (null
when outside it). A single model gives cosine scores and no `ranks`. Crops are `masked`. The indexes come from the
same content-named cache as the evaluation, so nothing is re-embedded once they exist. Why rrf is the default:
`results/street-rrf.md` (80 hand-judged garments).

## Outfit output

```
just embedder-match --photo path/to/photo.jpg --outfit [--person-weights yolo11n-seg.pt] [--person-conf 0.3]
```

Same chain, but every segmenter instance is searched (not one per class) and the garments are grouped by person. People
come from a COCO segmentation model (class 0, `retina_masks`, so each person has an instance mask at the photo's
resolution; no pose). A pixel inside exactly one person mask belongs to that person; a pixel inside two or more is
contested (nobody's); a pixel in none is unowned. A garment goes to the person owning at least `MIN_SHARE` 0.6 of its
pixels, beating the next candidate by `MARGIN` 0.15, when its centroid is at a plausible body height for its class
(`packages/core/src/coolhunter_core/association.py`: `REGIONS`, measured down the person's box). When two or more
people each own at least `SPLIT_SHARE` 0.25 of one garment mask (and at least `MIN_PIECE_AREA` 400 pixels of it), the
mask spans several people and is split: one garment per person, with the mask restricted to what that person owns, each
checked against `REGIONS`. Uncertain garments are left unassigned, never forced. A carried bag hangs outside its
owner's mask, so a bag nobody owns by pixels goes to the person whose mask it is within `PROX_MAX` 0.08 of (gap over
that person's box height) and that passes the bag height check, if that person leads the next one by `PROX_MARGIN` 0.04
(`--no-proximity` turns this off, on `match --outfit` and `outfit-build`; `predictions.json` then has no `distance`).
The plain `match` output is unchanged.

```
{"photo": str,
 "people": [{"person": {"index": int, "box": [x1, y1, x2, y2], "score": float},
             "garments": [garment, ...]}],          # people with no garment are listed too
 "unassigned": [garment, ...],                      # unknown or duplicate garments
 "notes": [str]}                                    # e.g. no person detected
garment = the plain match garment {"class", "score", "box", "items", ["note"]} plus
  "id": str,                                        # "<n>", or "<n>-s<k>" for a piece of a split mask (left to right)
  ["split_from": str,]                              # the parent garment's id, on a piece only
  "association": {"status": "assigned" | "unknown" | "duplicate", "person": int | null, "share": float, "reason": str},
  "region": "head" | "upper" | "lower" | "full" | "feet" | "accessory",
  ["instances": int, "instance_boxes": [[x1, y1, x2, y2], ...]]   # assigned paired-class garments only
```

Changed from the box-only version: `association.share` is the share of the garment's pixels the person owns (a piece's
share of its parent), split pieces are separate garments (retrieval runs per piece, on the piece's mask), and a
person's several instances of a paired class (`PAIRED`: footwear) are grouped into one garment with `instances` and
`instance_boxes` (most confident first; `box`, `score` and the items come from the most confident instance), so they no
longer appear as duplicates. Other classes are deduplicated per person and class (`association.dedupe`, `DUP_IOU` 0.5, `NEST_SHARE` 0.5): of two
instances whose masks have IoU >= 0.5 (the same garment detected twice) the more confident stays; of two with
intersection / smaller area >= 0.5 (one mostly inside the other) the larger stays, whatever its score; the loser goes to
`unassigned` as `duplicate` with its items, `association.person` and a reason naming the winner. Two instances that
hardly overlap are distinct: both stay assigned and are returned as separate garments of that person (each with its own
retrieval), so a person may hold several garments of one class. This relaxes the earlier "one garment per class per
person" rule. With no person detected every
garment is unassigned and `notes` says so.

### Segmentation strategy: `--strategy whole|person_first`

`whole` (default, nothing changes) segments the garments on the whole photo, then associates them with the people.
`person_first` (`coolhunter_core.person_first`, a composition of `coolhunter_core.people`, `association.associate` and
`association.dedupe`) detects the people first, crops the photo to each person's box grown by `PERSON_PAD` 0.10 (a
fraction of the box width and height on each side, clamped to the photo), runs the garment segmenter on that crop,
pastes the masks back into full-photo masks, and runs the existing association once over all crop garments with the
full people list. Keep rules: a garment (or split piece) from person i's crop is kept only when assigned to person i
(assigned to someone else: dropped, that person's own crop produces it); unknown garments are kept and de-duplicated
across crops (same class, mask IoU >= `DUP_IOU`, the higher score stays); then `dedupe` runs per person as in `whole`.
The constants (`PERSON_PAD`, `MIN_PERSON_SIDE` 64, `MAX_PEOPLE` 8) are fixed a priori and not tuned on any photo.

Edge cases: with no person detected, `person_first` falls back to the whole-photo segmentation and says so in `notes`
(design decision: there is nothing to crop; the same fallback applies when every crop was skipped); a person box under
64 px on either side gets no crop (noted); with more than 8 people only the 8 largest boxes are cropped (noted, the
association still sees everybody); a person at the photo edge gets a clamped crop. `outfit-build --strategy person_first`
writes to the usual folder with `-person-first` appended and does not store the notes (its files keep their schema).

### Strategy benchmark: `just strategy-bench`

Compares `whole` (A) and `person_first` (B) with the same detectors and the same association. Both parts cache one JSON per
photo and strategy in `ml/datasets/embedder-eval-strategy/` (gitignored), so a rerun with unchanged parameters loads no
model; it writes `ml/experiments/outfit_assembly/results/strategy-bench.md` and `.json` (numbers only) and
`ml/datasets/embedder-eval-strategy/disagreement.json`.

```
just strategy-bench [--extra-photos PATH ...] [--no-proximity] [--seg-conf 0.25] [--person-conf 0.3]
```

(a) Single-person recall, over the `single` snaps of `people.jsonl` that have labels in `snaps-mapped.jsonl` (the street
test's rule: non-ambiguous items plus `glasses` as sunglasses; the 8 street classes): per class the labelled items,
detected (the class is among the garments assigned to the main person, the tallest-box one), recall, and unlisted (the
garments of a street class the snap does not list that were assigned to the main person; a rough false-positive proxy),
and the median seconds per photo of each strategy (segmentation and association; the shared person detection is kept
apart). (b) Multi-person agreement, over the `multi` snaps plus `--extra-photos` (snap id = parent folder name, like
`outfit-build`): per snap and person the sorted class sets each strategy assigned, and a disagreement score (size of the
symmetric difference, summed over people). There are no labels for (b): it says how much the strategies differ, never
which is right.

Pre-registered reading of (a), written before any run and applied mechanically to the numbers: B is "better" for a class
if its recall exceeds A's by at least 5 points AND its unlisted count does not rise by more than 10 percent; otherwise "no
clear difference" (including when B is worse). Classes with fewer than 20 labelled items are marked small-sample. The
rule is in `benchmark.verdict` and in `docs/superpowers/plans/2026-12-03-person-first.md`.

## Labelling who wears what

Checks the person association on the multi-person OCEANS snaps (no retrieval, no catalog needed):

```
just outfit-build [--subset multi|single|all] [--force]   # -> ml/datasets/embedder-eval-outfit (gitignored): photos, masks, data.json, predictions.json
just outfit-assign                              # http://127.0.0.1:8766/ : click who wears each garment
just outfit-score                               # -> ml/experiments/outfit_assembly/results/outfit.md (+ .json)
```

Every detected garment instance and every piece of a split garment mask is labelled individually (paired instances are
not grouped here); `data.json` also lists each person's mask (`people[i].mask`, shown by the page's "show person masks"
checkbox) and never holds a prediction. `outfit-build` refuses to run when `assignments.json` already exists in the
output folder (the garment ids change with the association, so old labels would not match): move it away, or pass
`--force`.

In the page, pick a garment (its mask is highlighted) and click a numbered person, `nobody` (no detected person wears
it) or `can't tell`; keys: number, `n`, `t`, `u` to clear, arrows between garments, `[` and `]` between snaps. Labels are
saved to `assignments.json` after every click. The page never sees `predictions.json`, so the labelling is blind.
`outfit-score` refuses unfinished snaps (naming the garments), leaves "can't tell" out of the rates and reports, per
class and before dedupe, correct, wrong person (the critical rate), missed, correct abstain and assigned-to-nobody, plus
how the dedupe's kept garments compare to your labels. Split pieces count as individual garments (the report header says
how many there are). The free check on single-person snaps needs no labels:
`just outfit-build --subset single` then `just outfit-score --single` (`outfit-single.md`; the folder defaults to
`embedder-eval-outfit-single`).

### Presence labelling

A small hand-labelled set that measures both strategies (A whole-photo, B person-first) on garment accuracy and person
assignment together, without trusting either pipeline. For each image and each detected person you tick which of the 12
classes they wear and that are visible.

```
just presence-build --extra-photos <ern-01 photo> <ern-02 photo>   # -> ml/datasets/embedder-eval-presence (gitignored)
just presence-label                                                # http://127.0.0.1:8767/
just presence-score                                                # -> ml/experiments/outfit_assembly/results/presence.md (+ .json)
```

The images are fixed by a rule: the top 11 snaps by disagreement `score` in `embedder-eval-strategy/disagreement.json`
(highest first; ties by snap id ascending, ids compared as text, so `10` comes before `9`). It needs a finished
`strategy-bench`, and the same `--extra-photos` it used (ern-01 and ern-02 are extras). `data.json` is blind (no score,
strategy or class a pipeline found; snaps listed by id) and the class sets each strategy assigned go to
`predictions.json`, which the page never serves. `presence-build` refuses to run when `labels.json` exists, unless `--force`.

On the page, tick the classes of each numbered person (the letter shown on each button is its key), or press
`nothing visible to tick` (`n`) so an empty set is a deliberate answer; `u` flags `can't tell`. `not detected` holds
garments worn by people the detector missed. A person is finished once confirmed, ticked or flagged; a snap, when
"not detected" is answered too. Arrows move between people, `[` and `]` between snaps; `sort by selection` is applied on
load and on the button press only. Labels are saved to `labels.json` after every change. `show padded crop (diagnostic)`
(off by default, remembered) draws each person's padded person-first crop box, dashed, from the read-only `GET /api/crops`.

`presence-score` refuses unfinished snaps (naming them) and reports, per strategy, true and false positives and false
negatives per class and micro over (person, class) pairs, precision, recall and F1 (classes under 10 labelled pairs are
marked small-sample), and a paired comparison of the per-snap F1 (B minus A, winners, ties, mean). Garments a strategy
left unassigned count for neither side; people flagged `can't tell` are left out and counted; classes under `not
detected` are false negatives for both strategies. The 11 images were chosen where the strategies disagree most, so the
result compares them on contested cases and is not an absolute accuracy.

Batch 2 labels the remaining multi-person photos, so that the two batches together are the whole population (22 photos:
20 OCEANS multi snaps plus ern-01 and ern-02) and the union is not selected by disagreement. Build it into its own folder,
skipping what batch 1 holds; `--select remaining` takes every other snap in the cache ordered by snap id ascending as text
(not by score; `--n` caps the count), and `data.json` stays blind. Then label it and score both folders together:

```
just presence-build --select remaining --exclude-from ml/datasets/embedder-eval-presence \
    --out ml/datasets/embedder-eval-presence-2 --extra-photos <ern-01 photo>
just presence-label --dir ml/datasets/embedder-eval-presence-2
just presence-score --dir ml/datasets/embedder-eval-presence --dir ml/datasets/embedder-eval-presence-2
```

Batch 3 balances the evaluation with single-person photos: `--select random-singles --n N --seed S` draws N OCEANS snaps
tagged `single` in `people.jsonl` uniformly at random without replacement (`random.Random(S)` over the ids sorted as
text, so the draw does not depend on the file order; `--exclude-from` removes snaps already built; `--people` points at
another `people.jsonl`). Their class sets are read from the `strategy-bench` per-photo cache
(`<snap>.whole.json`, `<snap>.person_first.json`; a missing file stops the build, no model is run for the strategies).
`predictions.json` records each snap's `subset` (single or multi; extra photos count as multi); `data.json` does not.
When the scored folders hold both kinds, `presence-score` adds a stratified section: micro precision, recall and F1 of A
and B, and the paired comparison (with the bootstrap from 15 snaps), separately for multi-person and single-person snaps,
plus the union. The strata are reported separately and no weighting between them is applied. For folders built before the
`subset` field existed, it is read from `people.jsonl` (`--people`, default `ml/datasets/oceans-snaps/people.jsonl` when
present) or else taken as multi by the snap id pattern; the report says which.

With more than one `--dir` the snap ids must be disjoint (a repeated snap is refused), the scores are those of the union,
and the report adds a per-batch micro table (precision, recall, F1 for A and B). From 15 snaps the paired comparison also
reports a bootstrap over snaps (10,000 resamples, fixed seed): the mean F1 difference (B minus A) with a 95% interval.

### Adding your own photo

To label a photo of your own next to the OCEANS snaps, append it to the existing folder (nothing already built or
labelled changes, `assignments.json` stays; the snap id is the photo's parent folder name, so `ern-01` here):

```
just outfit-build --extra-photos ml/datasets/oceans-snaps/images/ern-01/22A961A1-6711-4C49-BC7C-F82AEDF855F5_1_105_c.jpeg
```

It needs a finished normal `outfit-build` first and refuses a snap id that already exists. The stored copy
(`photos/ern-01.jpg`) is rotated upright and re-saved without metadata, so the GPS data in the original is not kept.
Reload the labelling page afterwards; the new snap comes last.

## Judging

1. Open only the `sheet_*.jpg` files in the sheets folder. Do NOT open `key.json` until scoring: it says which
   embedder made which sheet.
2. Fill `judgments.csv` (Excel's "CSV UTF-8" with a BOM and `;` or tab delimiters are accepted; a repeated
   `(sheet, slot)` row is an error). Each sheet has one `outfit` row and one row per slot. Rate each slot 0 miss,
   1 same type, 2 looks alike; rate the overall outfit 0 to 2. Because retrieval is class-filtered, a slot rated 0
   usually means the segmenter mislabelled the garment. Leave unrated rows empty; they are ignored.
3. Run `just embedder-eval-score` with the filled file and the key.

Masked crops use a grey (128) fill while the Myntra catalog sits on white, which may favour the rectangular
style. To reach about 50 photos, add `--modanet-photos 20` next to the 30 OCEANS snaps.

## Street test set

Similarity search on garments cut from real street photos (OCEANS snaps with one prominent person). Everything is
written to `ml/datasets/embedder-eval-street/` (gitignored: the photos are licence restricted and never leave this
machine). Design: `docs/superpowers/specs/2026-12-02-street-test-set-design.md`.

1. `just street-build` cuts the queries (`queries.json`), checks the segmenter on the street photos
   (`segmenter-check.json`), samples about 40 test garments and pools each embedder's top 5 per garment
   (`pool.json` for the judge, `key.json` for scoring). Options: `--crop-style masked|rect`, `--models`,
   `--segmenter`, `--sample 40`, `--seed 0`, `--top 5`.
2. `just street-judge` serves the judging page on `http://127.0.0.1:8765/` (loopback only). Mark each candidate 1
   (same garment type, similar shape, close colour) or 0 with the keys `1` and `0`, `u` clears, arrows move.
   Judgments are saved to `judgments.json` as you go and survive a reload. The page shows no model, rank or score;
   do not open `key.json`.
3. `just street-score` writes `results/street.md` and `.json`: level 1 (automatic fine article type, all test
   queries with a fine type) and level 2 (the hand judgments), per embedder and per class, dev and test apart, with
   query counts and the segmenter table. The levels are never merged. `--level1-only` skips level 2; unfinished
   garments are an error naming them. Unjudged catalog rows count as not relevant, so re-pool (`street-build`)
   before comparing a newly added embedder.

To judge more garments without disturbing the pool, run `just street-build --extend --seed 1` (optionally
`--sample 40`, `--models dinov2 fashionclip`). It reads the existing `queries.json`, samples new test garments that
are not in `pool.json` with the new seed (a seed already used is refused; they are recorded in `key.json`), reuses the
cid of every catalog row already pooled, numbers new cids after the maximum, appends to `pool.json` and merges into
`key.json` (both replaced atomically, so a running judging server keeps working; reload the page). `judgments.json` is
never touched, and a plain `street-build` refuses to run while it exists. `key.json` records which embedders were
pooled for each garment (`_meta`); level 2 scores an embedder only on the garments it was pooled for, and the report
shows the count per embedder.

### RRF

Reciprocal rank fusion of dinov2 and fashionclip is tested as a third "embedder" named `rrf`, without touching the
pool: it adds candidates to the garments already there, keeps every cid, image and judgment, and appends only the
fused hits that were not candidates yet. Per garment each model searches its own class-filtered top 50, the two lists
are fused (`1/(60 + rank)` summed, ties to the lower row) and the fused top 5 is pooled; scoring uses the fused top 10.

```
just street-build --add-model rrf --seed 2   # a seed not used before; prints how many new candidates need judging
just street-judge                            # judge only the new candidates (reload the page)
just street-score                            # rrf appears next to the models, at both levels
```

The build loads dinov2 and fashionclip (not the other models) and refuses a seed already recorded in `key.json`.
`street-score` adds `rrf` by itself once `key.json` records it, and scores it only on the garments it was pooled for;
a new candidate left unjudged is an "unfinished garments" error naming the garment. The level 1 (fine type) table
gets an `rrf` row from the same fused ranking.

The split is computed, not stored: the 89 single-person snap ids ordered by `sha1(str(id))`, the first 25 are dev
(use them for choices such as the crop style) and the other 64 are test (the numbers to report).

## Outputs

- `results/a.md` and `results/a.json`: A1 and A2 tables; `results/a-notes.json`: catalog stats, crop and skip
  counts.
- `results/a-by-class.md` and `results/a-by-class.json`: the per-class weak spots, one table per crop style (masked,
  rect) with the unfiltered type@5 per class (rows) and model (columns) and the number of queries per class.
- `results/b.md` and `results/b.json`: `mean outfit`, `mean slot` and a `win vs <other>` column per other embedder.
- Sheets and judgments: `ml/datasets/embedder-eval-sheets/` (gitignored).

Results files hold aggregate numbers only.

## Licence caution

The catalog images and the street photos are copyrighted. They stay on this machine under `ml/datasets/` and
`data/` (gitignored) and are never committed, published or sent to a service. Sheets contain them, so they stay
local too.
