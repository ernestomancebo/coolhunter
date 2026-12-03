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
