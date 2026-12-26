# Cutting a garment out of its photo

Can OpenCV GrabCut, with no model, cut a garment out well enough for the wardrobe feature, or do we need the
u2netp ONNX model? The design asks for a usable cutout (no visible hanger) on 90% of photos, and for the cutout
to take under 4 seconds of a 6 second reading.

**Answer: neither meets 90%.** u2netp reaches 62% (31/50), GrabCut 26-30%. Use u2netp, not GrabCut.

## Variants

| variant | how it works |
| --- | --- |
| `u2netp` | u2netp at 320x320 with rembg's preprocessing, output min-max normalised, thresholded at 0.5 |
| `grabcut_rect` | GrabCut, 5 iterations, started from a rectangle inset 5% on each side |
| `grabcut_border` | GrabCut, 5 iterations, started from a mask: the 3% border strip is sure background, three Lab colours are fitted to it, and pixels far from all three are probable foreground |
| `u2netp_grabcut` | refinement: the u2netp mask starts GrabCut (eroded core sure foreground, outside a dilation sure background) |

Every photo is resized to a long side of 1024 first. No mask is post-processed, and no setting was tuned to a
photo or changed after looking at the results.

## Run it

From the repository root, with the photos in `ml/datasets/closet-cutout/images/` (see that folder's README) and
`u2netp.onnx` (from the rembg releases) somewhere outside the repository:

```
uv run --locked --with onnxruntime==1.32.0 python -I ml/experiments/closet_cutout/run.py \
    --photos ml/datasets/closet-cutout/images --model /path/to/u2netp.onnx --out /path/to/results
```

`--photos` defaults to the path above. `onnxruntime` is added for this run only; `pyproject.toml` and `uv.lock` are
unchanged. The full run takes about 7 minutes. `--out` receives `masks/<variant>/`, `sheets/sheet-N.jpg` (one
column per photo: original, then each variant on grey), `per_photo.csv` (time, coverage, 5-95% flag and pairwise
IoU) and one JSON per variant.

## Data

50 photos of single adult garments from `alexeygrigorev/clothing-dataset` (CC0), picked with seed 7; see
`ml/datasets/closet-cutout/README.md`.

## Results

Measured on a Mac (Apple M1 Max, CPU only, 2 threads; Python 3.14.2, onnxruntime 1.32.0, OpenCV 5.1.0).
**These are not the production container's timings or memory.**

| variant | usable | partly | failed | median s | p95 s | max s | peak MB | coverage in 5-95% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| u2netp | 31 (62%) | 18 (36%) | 1 (2%) | 0.29 | 0.30 | 0.31 | 514 | 50/50 |
| grabcut_rect | 13 (26%) | 37 (74%) | 0 (0%) | 3.60 | 9.05 | 13.67 | 596 | 50/50 |
| grabcut_border | 15 (30%) | 27 (54%) | 8 (16%) | 1.50 | 5.65 | 11.35 | 663 | 49/50 |
| u2netp_grabcut | 31 (62%) | 18 (36%) | 1 (2%) | 0.86 | 1.25 | 1.81 | 964 | 50/50 |

Times are for the cutout only, from a decoded and resized image to a mask; model loading (about 1.2 s once for
u2netp) is excluded. Peak memory is the whole process, including Python and the libraries.

The coverage check is no measure of quality: it passes almost every bad mask.

### Agreement between variants (IoU)

| pair | median | lowest | photos below 0.8 |
| --- | --- | --- | --- |
| u2netp / grabcut_rect | 0.92 | 0.41 | 15 |
| u2netp / grabcut_border | 0.94 | 0.00 | 13 |
| u2netp / u2netp_grabcut | 0.99 | 0.93 | 0 |
| grabcut_rect / grabcut_border | 0.96 | 0.04 | 16 |
| grabcut_rect / u2netp_grabcut | 0.92 | 0.41 | 15 |
| grabcut_border / u2netp_grabcut | 0.95 | 0.00 | 13 |

## Failure patterns

- **Hangers.** 13 photos have a hanger note below, and no variant gives a usable cutout for any of them: part of
  the hanger stays, usually inside the neckline. That alone is 26% of the set, so 90% is out of reach for every
  variant here. On the other 37 photos u2netp is usable on 31 (84%), still short of 90%; `grabcut_rect` on 13 and
  `grabcut_border` on 15.
- **Patterned and lined backgrounds** (tiles, floorboards, carpet, bedspreads). GrabCut's main weakness: it keeps
  blocks of floor, grout lines or a halo of carpet. u2netp mostly removes them.
- **Shoes.** All variants handle a pair on a calm floor or better, except that GrabCut often keeps floor between or
  around the shoes (usable: u2netp 5/6, `grabcut_rect` 1/6, `grabcut_border` 1/6).
- **Gaps in the garment** (between trouser legs, inside neck straps) keep background, with every variant on some photo.
- **Dark on dark** (39, a navy jacket on a brown door) leaves shadow or door attached. The sample has few such cases.
- **White on light** (10, 41) was not a problem here. A pale shirt on a pale wall (16) defeated u2netp.
- **Large prints and two-tone garments.** u2netp cut the white print out of a black t-shirt (04) and both dark
  sleeves off a mustard top (07). This would corrupt the colours read, not just the picture.
- **Colour near the background's.** `grabcut_border` can lose most or all of the garment (01, 04, 09, 14, 16, 23,
  37, 44): these are its 8 failures.
- **Garment touching the frame.** Both GrabCut variants assume the edge is background and clip it.

## Recommendation

- **Do not use GrabCut.** It is far less often usable, its slow cases exceed the 4 second budget (p95 9.1 s and
  5.7 s), and it is not lighter on memory than u2netp.
- **Use u2netp** if a model is acceptable at all. It is well within the time budget on this machine.
- **Skip the GrabCut refinement.** Same counts as u2netp (it gains 18 and 26, loses 36 and 37), three times the
  time and almost twice the memory.
- **The 90% target is not met.** It needs a decision: ask for photos without a hanger, flat, on a plain contrasting
  background (which on this set would still have to lift 84%), accept a lower bar, or test a stronger model. No
  other model and no capture guidance was tested.

## Limits

- 50 photos, small (about 27 KB each, long side 400-867 px) and upscaled to 1024. Phone uploads will be sharper,
  which may change both quality and GrabCut's behaviour.
- No ground truth. One rater graded by eye from the sheets, with enlargements for close calls, knowing which
  variant was which. Treat differences of a few photos as noise.
- "Usable" judges the picture. Whether a "partly" cutout still gives correct colours was not measured.
- One timing run per photo.
- The sample is not the product's users: 13/50 on hangers may be far from what they upload.

## Per-photo grades

Usable: the whole garment, no hanger, no noticeable background (a thin edge halo or a few specks are allowed).
Partly: hanger visible, background left, or garment pieces missing. Failed: most of the garment is gone or the
result is mostly background, or so much is missing that the picture does not show the garment.

| photo | u2netp | rect | border | u2netp+gc | notes |
| --- | --- | --- | --- | --- | --- |
| 01-t-shirt | usable | usable | failed | usable | map print only survives in border |
| 02-t-shirt | usable | partly | partly | usable | bedspread left in; stripes eaten (border) |
| 03-t-shirt | partly | partly | partly | partly | hanger |
| 04-t-shirt | partly | partly | failed | partly | chest print cut out (u2netp, hybrid); frame-edge clipping (rect); only print survives (border) |
| 05-t-shirt | usable | partly | partly | usable | floor tiles and grout lines |
| 06-t-shirt | usable | usable | usable | usable |  |
| 07-longsleeve | partly | partly | partly | partly | sleeves lost (u2netp, hybrid); grout line |
| 08-longsleeve | usable | partly | partly | usable | floor tiles |
| 09-longsleeve | partly | partly | failed | partly | hanger tips; sleeve lost (u2netp, hybrid); bedspread |
| 10-longsleeve | usable | usable | usable | usable |  |
| 11-longsleeve | partly | partly | partly | partly | hanger; sleeve clipped or lost |
| 12-shirt | usable | usable | partly | usable | red cloth patches (border) |
| 13-shirt | partly | partly | partly | partly | hanger and lamp glare |
| 14-shirt | partly | partly | failed | partly | hanger; body lost (border) |
| 15-shirt | partly | partly | partly | partly | hanger |
| 16-shirt | failed | partly | failed | failed | half the shirt or more lost; hanger and box (rect) |
| 17-pants | usable | usable | usable | usable |  |
| 18-pants | partly | partly | partly | usable | grout lines and floor tiles |
| 19-pants | usable | partly | partly | usable | red cloth at hems and crotch |
| 20-pants | partly | usable | usable | partly | floor between legs |
| 21-pants | usable | partly | partly | usable | floor between legs |
| 22-pants | usable | partly | usable | usable | sheet between legs |
| 23-shorts | usable | partly | failed | usable | bed cover; shorts lost (border) |
| 24-shorts | usable | usable | usable | usable |  |
| 25-shorts | usable | partly | usable | usable | towel |
| 26-shoes | partly | partly | partly | usable | pieces of other shoe; shelf; heel lost |
| 27-shoes | usable | partly | partly | usable | floor |
| 28-shoes | usable | partly | partly | usable | shoes clipped |
| 29-shoes | usable | partly | partly | usable | floor |
| 30-shoes | usable | usable | usable | usable |  |
| 31-shoes | usable | partly | partly | usable | floor tiles |
| 32-dress | usable | partly | usable | usable | neckline lost (rect) |
| 33-dress | usable | usable | usable | usable |  |
| 34-dress | usable | usable | usable | usable |  |
| 35-dress | usable | partly | partly | usable | straps broken; bodice hole |
| 36-outwear | usable | partly | partly | partly | floor under the arm |
| 37-outwear | usable | partly | failed | partly | other jacket or floor left; jacket lost (border) |
| 38-outwear | usable | partly | partly | usable | sheet blob |
| 39-outwear | partly | partly | partly | partly | hanger, door, dark-on-dark shadow |
| 40-outwear | partly | partly | partly | partly | hanger |
| 41-outwear | usable | partly | usable | usable | hood clipped (rect) |
| 42-skirt | usable | partly | partly | usable | carpet halo |
| 43-skirt | usable | usable | usable | usable |  |
| 44-skirt | partly | partly | failed | partly | fills the frame; hanger clips; pieces lost |
| 45-hoodie | usable | partly | partly | usable | floor tiles |
| 46-hoodie | partly | partly | partly | partly | hanger |
| 47-blazer | partly | partly | partly | partly | hanger |
| 48-blazer | partly | partly | partly | partly | hanger |
| 49-polo | usable | usable | usable | usable |  |
| 50-top | partly | usable | usable | partly | background inside neck strap |
