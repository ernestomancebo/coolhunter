# Fashion Product Images (Small)

Catalog images and metadata for testing the retrieval pipeline. The images are
not committed; this card is.

- Source: Kaggle `paramaggarwal/fashion-product-images-small`
  (https://www.kaggle.com/datasets/paramaggarwal/fashion-product-images-small)
- Downloaded: 2026-12-01 from `https://www.kaggle.com/api/v1/datasets/download/paramaggarwal/fashion-product-images-small`
- Archive: 565 MB; 44,441 images in `images/` and `styles.csv` (44,446 rows;
  a copy also sits in `myntradataset/`)
- Columns: id, gender, masterCategory, subCategory, articleType, baseColour,
  season, year, usage, productDisplayName
- Images are 60x80 pixels (all 300 sampled). Too small for a fair match against
  street-photo crops; see the full-resolution variant.
- Retailer: Myntra (India). No Spanish, Italian or Japanese brands.
- **Licence: not verified.** A third-party mirror lists MIT; the archive has no
  licence file. Confirm on the Kaggle page before any commercial use.
- No street-photo pairs, so exact-product retrieval cannot be scored with it.
