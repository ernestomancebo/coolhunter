# Fashion Product Images (full resolution)

Catalog images and rich metadata for the retrieval experiments. The data is not committed; this card is.

- Source: Kaggle `paramaggarwal/fashion-product-images-dataset`
  (https://www.kaggle.com/datasets/paramaggarwal/fashion-product-images-dataset)
- Downloaded: 2026-12-02 from `https://www.kaggle.com/api/v1/datasets/download/paramaggarwal/fashion-product-images-dataset`
  (24.77 GB zip, integrity check passed). The zip holds two identical copies of the data; only the
  top-level `fashion-dataset/` copy was extracted (15 GB).
- Contents: 44,441 photos in `fashion-dataset/images/`, `styles.csv` (44,446 rows), `images.csv`
  (filename to the original retailer image URL), and one JSON per product in `styles/` (44,446).
- Photo sizes (200 sampled): 1080x1440 (52%) and 1800x2400 (48%). Product shots on plain backgrounds.
- Per-product JSON includes: brandName (423 distinct brands), baseColour and colour1/colour2, gender,
  ageGroup, articleType, season, year, usage, price, articleAttributes (Pattern, Fabric, Sleeve Length,
  Fit, Neck, Occasion, Length ... each on a subset of products), descriptors and extra image views.
- Retailer: Myntra (India). Skewed to Indian-market items (kurtas, sarees) and mass-market sports brands.
- Brand overlap with the OCEANS street snaps (21 brands romanised, 59 mapped items): present: Adidas,
  Asics, Converse, Levi's, New Balance, Nike, Puma, Vans. Absent: Uniqlo, Zara, Supreme, Barbour,
  Beams, Comme des Garcons, Gap, Dr. Martens, Muji, New Era, North Face, Patagonia. About 13% of
  mapped OCEANS items have their brand here.
- **Licence: not verified.** A Hugging Face mirror lists MIT, which is secondhand. Confirm on the Kaggle page
  before any commercial use. The images are the retailer's; keep them local and do not redistribute.
- No street photos and no street-to-shop pairs, so it can only serve as the catalog side.
