# Person-first segmentation: design note and benchmark reading

Follows `2026-12-03-outfit-assembly.md` (its global constraints and commit rules apply). Code:
`ml/experiments/outfit_assembly/person_first.py` and `benchmark.py`; tests `tests/test_outfit_person_first.py` and
`tests/test_outfit_benchmark.py`; reference `ml/experiments/embedder_eval/README.md`.

## Why

Pipeline A ("whole") segments the garments on the whole photo and then ties them to people. On crowded photos a
garment mask can span two people and a small person's garments are segmented at a low effective resolution. Pipeline B
("person_first") asks the segmenter about one person at a time, on a crop around that person, and reuses the association
unchanged. Whether that helps is an empirical question; this note fixes the design and the reading of the results
before anything is run.

## Design of B (constants fixed a priori, exported, not tuned on any photo)

1. People: the existing `person_masks` (the same detector and confidence as A).
2. For each person: crop = the person's box grown by `PERSON_PAD = 0.10` (a fraction of the box width and height on each
   side, clamped to the photo). The garment segmenter runs on the crop (a PIL image, no temp files) with the same
   confidence and retina masks as `segmenter_queries`; each mask is pasted into a full-photo boolean mask.
3. All crop garments (class, mask, score, source person) go through the existing `associate.associate` ONCE with the full
   people list, so splitting, ownership, plausible region, bag proximity, `MIN_SHARE` and `MARGIN` behave as in A.
4. Keep rules (the only new logic): a garment, or a piece of a split mask, from crop i is kept only when assigned to
   person i (assigned to another person: dropped, that person's own crop produces it); unknown garments are kept and
   de-duplicated across crops (same class, mask IoU >= `DUP_IOU`, the higher score stays); then `associate.dedupe` runs
   per person exactly as in A.
5. The output has the entry format of `associate`/`dedupe`, so `OutfitMatcher`, `outfit_build` and `outfit_score` take
   either. The switch is `strategy="whole" | "person_first"` (`person_first.segment_photo`), exposed as `--strategy` on
   `outfit-build` and `match --outfit`; the default is `whole` and a golden test proves its output did not change.

Edge cases: no person detected, or every crop skipped: B falls back to the whole-photo segmentation and says so in
`notes` (design decision: there is nothing to crop, and an empty result would be worse than A's); a person box under
`MIN_PERSON_SIDE = 64` px on either side: no crop, noted; more than `MAX_PEOPLE = 8` people: only the 8 largest boxes are
cropped, noted, the association still sees everybody; a person at the photo edge: clamped crop.

Known limits: an unknown garment is de-duplicated only against other unknown garments of other crops, not against an
assigned garment of the same mask from another crop; the 8-person cap and the 64 px floor are untested guesses.

## Benchmark (`just strategy-bench`)

(a) Single-person recall over the labelled `single` OCEANS snaps (street rule: non-ambiguous items plus `glasses` as
sunglasses, 8 street classes): per class labelled items, detected (class present among the garments assigned to the
tallest-box person), recall, unlisted (detected garments of classes the snap does not list), and the median seconds per
photo of each strategy. (b) Multi-person agreement over the `multi` snaps plus `--extra-photos`: per snap and person the
class sets, a disagreement score (symmetric difference summed over people), and the counts each strategy assigns that
the other does not. No labels exist for (b): it supports no accuracy claim.

### Pre-registered reading of (a), written before any run

- B is "better" for a class if its recall exceeds A's by at least 5 points AND its unlisted count does not rise by more
  than 10 percent.
- Otherwise: "no clear difference" (this includes B being worse; no third label exists).
- Classes with fewer than 20 labelled items are marked small-sample.
- Recall is pooled over the dev and test splits (no tuning happens here); unlisted is a rough false-positive proxy, since
  an unlisted garment can really be worn.
- Cost (median seconds) is reported next to the verdict and is not part of it.
