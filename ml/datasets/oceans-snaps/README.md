# OCEANS street snaps (trial sample)

Street photos, each with a list of worn garments (category and brand).
The photos and metadata are not committed; this card is.

- Source: OCEANS (oceans.tokyo.jp), street snaps section (`/snap/list`, `/snap/detail/{id}`),
  published by linkties Co., Ltd.
- Fetch more: `just oceans-snaps --limit 30` (see [OCEANS street snaps](../../../docs/experiments.md#oceans-street-snaps-private-evaluation-only)). It continues from what is already here
  and takes the newest snaps, so later runs return different ids than the trial below.
- Collected: 2026-12-02 with `ml/experiments/oceans_snaps/snaps.py` (3 s between page requests,
  1.5 s between images, stops on the first server error, resumable).
- Sample: 30 snaps (ids 13082 to 13109), 34 MB, 213 labelled items, every item with a brand.
  Main photo is about 800x1200; 5 to 13 more photos per snap (editor shots).
- Metadata per snap (`snaps.jsonl`): title, place, season, tags, items (category id and name, brand id
  and name), image URLs.
- Labels are photo-level: which garments are worn and their brand. There are no masks or boxes. Some
  listed items may be hidden in the photo (watch, ring, belt).
- Categories are Japanese ("シューズ", "ジャケット", "デニム"); they need mapping to our 12 classes.
- robots.txt (checked 2026-12-02) allows `/snap/` and does not name AI crawlers. No terms-of-use page
  was found on the site. The footer reads "(c) OCEANS & linkties Co., Ltd. ALL RIGHTS RESERVED."
- **Licence: none granted.** The photos are the publisher's. Private evaluation only: do not
  redistribute, do not publish, do not train on them. Ask the publisher before collecting more or
  using them beyond local testing.
- Not single person only: about a quarter of the first 30 snaps show two prominent people. `people.jsonl`
  (`just oceans-people`) tags each snap `single`, `multi` or `none`, so evaluations can run on each subset.
