# Outfit-matching embedder evaluation: design

Written from the conversation of 2026-12-02. Anything marked *(my call)* was not stated by the user.

## Intent

The product returns, for a street photo of one person, store items that make a **similar outfit**. We are
choosing the image embedder that does this best. The match is about the look of the whole outfit, not about
finding one specific garment or brand.

## Goals

- Compare three embedders (FashionCLIP, DINOv2, OpenCLIP) on single-person photos.
- Compare two crop styles for each garment: masked (background filled) and rectangular.
- Judge at outfit level: one retrieved item per garment slot, shown together as a retrieved outfit.
- Produce a short report: a winner, and the per-class weak spots.

## Non-goals and anti-goals

- No brand matching and no exact-product matching. Brand overlap between the street photos and the catalog
  is about 13%, and the aim is the look anyway.
- No multi-person photos and no pose model in this round.
- No training or fine-tuning of embedders. Inference only.
- No rentals: everything runs on this Mac (MPS or CPU).
- Failure even if it "works": publishing, committing or sharing any catalog or street image.

## Data

- **Catalog:** Myntra full resolution, `ml/datasets/fashion-product-images-full/` (44,441 photos, per-product JSON
  with `baseColour`, `gender`, `articleType`). Licence unverified; local only.
- **Street queries:** (a) ModaNet validation photos, cut with the true masks (cleaned 12-class masks);
  (b) the 30 OCEANS snaps in `ml/datasets/oceans-snaps/`, cut with our segmenter. Local only.
- **Segmenter for (b):** the best checkpoint available, currently epoch 75 of the 12-class run; swap in the
  final checkpoint when the mosaic-off run finishes. *(my call)*
- **Classes:** our 12 (bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear,
  scarf/tie). Catalog items outside them are kept as `unsupported` and never returned.

## Approaches considered (user picked A and B together, on 2026-12-02)

- **A. Automatic proxy scores.** Cheap and repeatable. Cannot say whether an outfit looks right.
- **B. Hand-judged outfit sheets.** The only measure of what a user sees; costs about an hour of judging.
- **C. Synthetic pairs / D. a different catalog first.** Deferred.
- **Chosen:** A on everything, B on the top candidates only. Exact search with a FAISS flat inner-product index over
  unit-norm vectors, as the Notion plan suggests for the local baseline; no approximate index and no vector
  database at this size. NumPy is the test oracle. *(changed after the user asked about FAISS)*

## Experiments

- **A1 type agreement@K.** For each query crop of class c, the share of the top-K catalog items whose mapped
  class is c, with and without the class filter. K = 1, 5, 10.
- **A2 catalog perturbation.** Query with an altered Myntra photo (crop, blur, colour jitter); report the share of
  top-K neighbours (excluding the item itself) with the same `articleType` and the same `baseColour`. It tests
  how much type and colour each embedder keeps without any outside labels.
- **B outfit sheets.** For about 50 query photos, a sheet shows the photo and, per detected garment, the top-1 item
  from each model. Models are shuffled and unlabelled. Ratings: per slot 0 miss, 1 same type, 2 looks alike;
  overall outfit 0 to 2. Report mean ratings and pairwise win rate.

## Constraints

- Single person per photo. Fixed seeds. Results under `ml/experiments/embedder_eval/results/` hold aggregate
  numbers only; images and per-photo text stay in gitignored folders.
- Python 3.14, `uv`, ruff clean, tests in `tests/` run with `discover -s tests`.

## Left to the builder

Batch sizes, padding for rectangular crops, the neutral fill colour, minimum crop size (suggest 32 px), and the
layout of the judging sheet.
