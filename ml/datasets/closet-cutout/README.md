# Closet cutout photos

50 photos of single garments, for the cutout experiment in `ml/experiments/closet_cutout/`. The photos are not
committed; this card is.

- Source: `alexeygrigorev/clothing-dataset` (https://github.com/alexeygrigorev/clothing-dataset).
- Licence: CC0 1.0 (copy in `LICENSE`).
- Selection: 50 adult items (`kids` is False in `images.csv`), sampled with seed 7 with fixed counts per label.
  `picked.csv` records which source image each number is.
- Per-label counts: T-Shirt 6, Pants 6, Shoes 6, Outwear 6, Longsleeve 5, Shirt 5, Dress 4, Shorts 3, Skirt 3,
  Hoodie 2, Blazer 2, Polo 1, Top 1.
- Photos are small, about 27 KB each.

## Layout

```
images/NN-label.jpg   the 50 photos; NN is `n` in picked.csv
picked.csv            n, label, source image id
images.csv            the source dataset's index (image, sender_id, label, kids)
contact-sheet.jpg     all 50 on one page
LICENSE               the source's licence
```
