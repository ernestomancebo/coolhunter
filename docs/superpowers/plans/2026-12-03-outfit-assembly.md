# Outfit assembly: person boxes, geometric association, per-person response

Bead: coolhunter-vision-0nz. Notion plan (by title): "Coolhunter — upload a picture of an outfit and pull matching looks
from stores", phase 3 "Outfit understanding". Similarity search only; no generation step.

## Decisions (owner, 2026-12-03)

- First version uses **person boxes only**, no pose. Pose is added only if the box baseline fails on the multi-person
  snaps; the schema must not depend on how a garment was assigned.
- Ground truth: the owner hand-labels the 11 `multi` OCEANS snaps with a click-to-assign page, plus a free check on the
  89 `single` snaps. Thresholds below are fixed up front and evaluated once: no tuning on these photos.
- A wrong person is worse than "unknown": the plan says uncertain associations are unknown, never forced.

- **Amendment (owner, 2026-12-03): person boxes -> person instance masks (still no pose).** On the 11 multi-person
  OCEANS snaps person boxes overlap and the segmenter sometimes returns ONE garment mask spanning two adjacent people
  (e.g. one pants mask 52% / 51% inside two boxes); 22 of 127 garments have at least 25% of their mask inside two person
  boxes, and box overlap cannot say which pixels belong to whom. Association now uses COCO person instance masks
  (`yolo11n-seg.pt`, class 0): a pixel in exactly one person mask is that person's, a pixel in two or more is contested
  (nobody's), a pixel in none is unowned. A garment mask that two or more people each own at least `SPLIT_SHARE = 0.25`
  of (and at least `MIN_PIECE_AREA = 400` px of) is split into one garment per person; otherwise the best owner needs
  `MIN_SHARE = 0.6` and a `MARGIN = 0.15` lead (both unchanged). Paired classes (`PAIRED`: footwear) of one person are
  one item in the response. The thresholds stay fixed a priori and evaluated once: no tuning on these photos. Caveat:
  `SPLIT_SHARE` and `MIN_PIECE_AREA` were set after viewing the 11 multi snaps, so the multi-person score may be
  optimistic; the 89 single-person snaps are the independent check.

- **Dedupe rule changed (2026-12-03).** After hand-checking 9 duplicate groups, "keep the highest score per class and
  person" was wrong in 2: a high-scoring sleeve sliver beat the whole coat it sits in, and a separate small outer that
  does not touch the kept one was dropped. New rule in `associate.dedupe`: per (person, class), by descending score,
  mask IoU >= `DUP_IOU` 0.5 is a true duplicate (higher score stays); else intersection / smaller area >=
  `NEST_SHARE` 0.5 means nested (the larger stays, whatever its score); else both stay assigned, which relaxes "one
  garment per class per person". The constants were set a posteriori, after seeing those 9 groups, so results on them
  are optimistic. `outfit-score`'s duplicates section is unchanged (kept versus dropped against the owner's labels;
  the group counts no longer split by rule).

- **Proximity rule for bags (2026-12-03).** On 146 hand-labelled garments the association never assigned a wrong person
  (0.0%), but 8 of the 10 garments it left unknown were bags (2 of 10 bags assigned); on the 89 single-person snaps 15
  of 22 detected bags are unknown. A carried bag hangs outside the person's mask, so the share rule leaves it unknown.
  Rule added in `associate.associate(..., proximity=True)` for `PROXIMITY_CLASSES = {"bag"}` only, and only for a bag the
  pixel rules left unknown as "no person owns it" (never "too close to call", "implausible region" or "empty mask";
  assigned and split garments are untouched): distance to a person = smallest pixel gap from the bag mask to that
  person's mask (`cv2.distanceTransform`, 0 when touching or overlapping) over that person's box height;
  `PROX_MAX = 0.08`, `PROX_MARGIN = 0.04`; candidates are people within `PROX_MAX` whose box passes the `REGIONS['bag']`
  height check; the nearest wins when alone or ahead of the second by `PROX_MARGIN`, else unknown ("too close to call
  (proximity)"). `--no-proximity` on `outfit-build` and `match --outfit` reproduces the earlier behaviour exactly. The
  constants were fixed a priori from the principle, before the 9 new multi-person photos were built or labelled; the 11
  older multi-person snaps and the single-person snaps were used only to see the failure, so the NEW photos are the test.

## Global constraints

- Code under `ml/experiments/` (new package `ml/experiments/outfit_assembly/` for the new modules; the Matcher change stays
  in `ml/experiments/embedder_eval/pipeline.py`); tests in `tests/` (unittest, run with
  `uv run --locked python -m unittest discover -s tests`; shared fakes in `tests/embedder_fakes.py`).
- Reuse, do not copy: `oceans_snaps/people.py` (`detect`), `embedder_eval/queries.py` (`segmenter_queries`, `crop`),
  `pipeline.Matcher`, `fusion.py`, `index.py`. torch is imported before faiss.
- No new dependencies. No images, nothing under `ml/datasets/` or `runs/` committed. OCEANS photos never leave this
  machine: servers bind 127.0.0.1 only.
- Do not touch or stage `.beads/metadata.json`, `.env.example`, `pyproject.toml`, `uv.lock`.
- Commits on master with explicit pathspecs (`git add <each file>`), plain imperative subject lines, NO Co-Authored-By,
  NO session id or link, NO mention of Claude/AI/agents/automation. Pre-commit hooks sometimes reformat files and reject
  the first commit: after each commit run `git log -1 --format=%s` and `git status --short`, re-add and re-commit until
  the commit exists. Commit only when `uv run --locked ruff check && uv run --locked python -m unittest discover -s tests`
  is green. TDD: watch each new test fail first. Do not dispatch subagents.

## Task 1: association module (pure functions)

`ml/experiments/outfit_assembly/associate.py` + `tests/test_outfit_associate.py`.

- Input garment: `{"class": str, "mask": bool HxW ndarray, "score": float}`; person: `{"box": [x1, y1, x2, y2] pixels,
  "conf": float}`.
- Constants, fixed a priori and exported: `MIN_SHARE = 0.6`, `MARGIN = 0.15`, and `REGIONS`: class -> (low, high) allowed
  range for the garment's mask centroid height measured down the person's box (0 = top edge, 1 = bottom edge):
  headwear (-0.10, 0.25), sunglasses (0.00, 0.30), scarf/tie (0.10, 0.45), top (0.10, 0.65), outer (0.10, 0.75),
  dress (0.15, 0.90), bag (0.20, 0.95), belt (0.35, 0.65), pants (0.40, 0.95), skirt (0.40, 0.90), shorts (0.40, 0.80),
  footwear (0.75, 1.05).
- `share(mask, box) -> float`: area of the mask inside the box divided by the whole mask area (0 for an empty mask).
- `associate(garments, people, min_share=MIN_SHARE, margin=MARGIN) -> list[dict]` one result per garment, in order:
  `{"person": index | None, "status": "assigned" | "unknown", "share": best share, "reason": str}`.
  Rule: a person is a candidate when the garment's centroid height lies inside the class's `REGIONS` range for that
  person's box; among candidates take the highest share; assigned only if that share >= `min_share` and it beats the
  second candidate's share by >= `margin` (a single candidate only needs `min_share`); otherwise unknown with a reason
  ("no person contains it", "implausible region", "too close to call", "empty mask").
- `dedupe(garments, results) -> results`: one garment per class per person; the highest score keeps `assigned`, the
  others become `{"status": "duplicate", "person": same, ...}`.
- Tests with synthetic boolean masks and boxes: single clear person, two side-by-side people, overlapping boxes where
  the region check decides, a garment in nobody's box, margin tie, footwear at the bottom vs at the top of a box,
  empty mask, duplicate tops, no people at all (everything unknown), the thresholds at the exact boundary.

Commit: "Associate garments with people by box overlap and body region".

## Task 2: per-person response (`OutfitMatcher`)

`ml/experiments/embedder_eval/pipeline.py` (composition around the existing `Matcher`; do not change `Matcher.match`
results) + `tests/test_outfit_matcher.py`.

- `OutfitMatcher(matcher, person_model, conf=0.3)` with `match(photo_path, k=5) -> dict`:
  `{"photo": str, "people": [{"person": {"index": int, "box": [...], "score": float}, "garments": [garment, ...]}],
  "unassigned": [garment, ...], "notes": [str]}` where each `garment` is the Matcher's garment dict (class, score, box,
  items, optional note) plus `"association": {"status", "share", "reason"}` and `"region"` (the class's body-region group
  from `REGIONS`: head, upper, lower, full, feet, accessory; define the mapping in associate.py).
- Uses ALL segmenter instances of the photo (not one per class): `queries.segmenter_queries` already returns every
  instance; run retrieval for each. Person detection uses the same detector/`detect` as `people.py`.
- Duplicates and unknowns go to `unassigned` (duplicates keep their items and carry `status: "duplicate"` with the person
  index). People with no garment are still listed. No people detected: everything is `unassigned` and `notes` says so.
- A `single`-snap sanity path: nothing special, same code.
- CLI: `run.py match --outfit` prints the structure above as JSON (the plain `match` output is unchanged); Justfile
  `embedder-match` already forwards args. README (`ml/experiments/embedder_eval/README.md`): short "Outfit output" section
  with the schema.
- Tests with fakes (segmenter fake returning several masks, fake person model, fake retriever): two people each get their
  own top; an ambiguous garment goes to `unassigned`; the plain `match` regression; no people; JSON-serialisable output.

Commit: "Return the matched garments grouped by person".

## Task 3 (later, separate dispatch): click-to-assign page and scoring

Not part of this dispatch. Sketch for the next one: a local page (reuse the server helpers from `judge.py`) showing each
multi snap with coloured person boxes and garment overlays so the owner clicks the person for each garment (blind to the
predictions); then `outfit_score.py` reporting assignment accuracy, unknown rate, wrong-assignment rate per class, plus the
single-person check over the 89 `single` snaps.

## Report

Write the full report to the path the controller gives you; return only status, commit hashes, one-line test summary and
concerns.
