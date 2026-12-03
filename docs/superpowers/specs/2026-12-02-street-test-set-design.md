# Street test set and retrieval scoring: design

Bead: coolhunter-vision-2rz. Builds on the embedder evaluation (`2026-12-02-embedder-eval-design.md`) and the
retrieval metrics in `ml/experiments/embedder_eval/retrieval_metrics.py`. This is similarity search over a catalog;
there is no generation step.

## Intent

Measure how well each embedder finds catalog items that look like a garment cut from a real street photo. The
catalog photos are clean and front-facing; the queries are not. This is the domain shift the Notion plan names as a
main risk, and the perturbed-catalog test (evaluation A) does not measure it.

## Data and limits (facts from the 100 fetched OCEANS snaps)

- 89 snaps show one prominent person (`people.jsonl` subset `single`); 11 show several (`multi`, held out for the
  outfit-assembly bead `0nz`).
- The 89 carry 497 items mapped to our classes: footwear 89, pants 88, top 86, outer 80, headwear 49, sunglasses 49,
  bag 30, belt 26. There are no dress, skirt, shorts or scarf/tie items, so those classes cannot be tested on street
  photos. 51 items are flagged ambiguous (nearly all glasses).
- Labels are photo-level: which garments are worn, in Japanese categories, plus brand and free-text hashtags. There
  are no masks, no per-item colour, and no street-to-shop pairs. Exact-product matching therefore cannot be measured
  here; it stays a perturbation-only check until paired data exists.
- Licence: the photos are for private evaluation only, never training. There is no train split to protect from
  leakage; the dev split below exists so that choices are not tuned on the reported numbers.

## Goals / non-goals

Goals: a fixed, documented set of street queries; a cheap automatic relevance level for all of them; a real
human-judged level for a sample; per-embedder, per-class Recall@1/5/10, hit@K, mAP@K, NDCG@K; a street-domain check
of the segmenter.

Non-goals: exact-product matching; multi-person photos; classes with no street data; training or fine-tuning on
these photos; brand matching (out of scope by decision).

## Design

### Queries

A query is one garment: the segmenter's highest-confidence mask for a class (same rule as `best_per_slot`), kept only
when the snap's labels list that class. Ambiguous items and classes outside the eight are excluded. Crops that
`queries.crop` rejects are counted and left out. The crop style (masked or rect) is chosen on dev.

Segmenter street check, reported separately: for each labelled non-ambiguous class in a `single` snap, whether the
segmenter found that class at all (detection recall per class), and the share of detections of a class the snap
does not list (a rough false-positive rate, since unlisted garments can still be worn).

### Split

By snap id so all queries of a snap stay together: order the 89 snap ids by `sha1(str(id))`; the first 25 are
**dev**, the other 64 are **test**. Dev is used for choices (crop style, K, relevance wording). The numbers we report
come from test only. The split is computed, never stored by hand, and does not depend on the seed arguments.

### Relevance level 1: automatic fine type (all test queries)

A catalog row is relevant when its Myntra `article_type` is in the set mapped from the snap's English label
(jeans, t-shirt, cut-and-sew top, shirt, sweatshirt, hoodie, knit sweater, jacket, denim jacket, coat, cardigan,
vest, down vest, down jacket, fleece). The table is built from the article types actually present in the catalog and
checked against counts. Labels that are generic (shoes, pants, hat, bag, belt, glasses) have no fine type: those
queries are excluded from this level, because it would restate the class filter. Colour is not used (no reliable
source). Search is class-filtered, as in production.

### Relevance level 2: pooled hand judgment (about 40 test garments)

- Sample about 40 test garments stratified by class, at least 2 per class, seeded.
- Pool: the union of each embedder's top-5 for that garment. Candidates are shown in random order with the model
  names hidden; one sheet per garment: the street crop on top, candidates below.
- Judgment per candidate: 1 = acceptable as a similar item (same garment type, similar shape, and close colour),
  0 = not. Roughly 9 unique candidates per garment, about 360 judgments.
- A garment's relevant set is its candidates judged 1. Unjudged catalog rows count as not relevant (pooling bias:
  an embedder added later, whose top results are not in the pool, is penalised; re-pool before comparing it).
- Garments with no relevant candidate are reported (they show where the catalog has nothing to offer) and left out
  of the means.

### Metrics

`retrieval_metrics.summarise` with ks (1, 5, 10): recall, hit, mAP, NDCG, per embedder and per class, with the
query count at each level. Test and dev are reported separately. Level 1 and level 2 are never merged.

## Approaches considered

1. Automatic relevance only. Free, but trivial for the generic classes and blind to colour and look.
2. Hand judgment only. Honest, but covers few garments and gives no cheap check across all of them.
3. Both (chosen by the user): automatic on all test queries, pooled judgment on a sample.

## Build notes (left to the builder, my calls)

- New module `ml/experiments/embedder_eval/street_set.py`: split, query building, fine-type table, pooling, judgment
  file read and write. Sheets reuse the layout code in `judging.py` where it fits; do not duplicate it.
- `run.py` subcommands `street-build`, `street-sheets`, `street-score`, with Justfile recipes. Outputs go under
  `ml/datasets/` (gitignored); the table and the split rule are code, so they are committed.
- Tests use fake embedders and fake segmenters like the existing ones; no model downloads.
- Not part of this bead: the full embedder evaluation, attribute labels, the multi-person set.
