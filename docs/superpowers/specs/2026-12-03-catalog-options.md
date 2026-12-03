# Product catalog options: datasets, retailer APIs and feeds

Research for bead `coolhunter-vision-e0y`, 2026-12-03. Every page below was read on **2026-12-03** unless a row
says otherwise; terms change, so re-read a page before relying on it. "Unverified" means the page could not be
read or did not answer the question; no licence term below is guessed.

This is research, not legal advice: a lawyer should confirm the terms before any commercial use.

What we need from a catalog: product images we may store, embed (DINOv2, FashionCLIP) and show as results; our
12 classes; ideally Spain, Italy and Japan; product URL, category, colour, brand, price; later, street-to-shop
pairs for fine-tuning (bead `6jn`). Similarity search only, no generation, no exact-SKU or brand matching.

## 1. Summary and recommendation

**Track 1, evaluation and prototyping now: GLAMI-1M, with Amazon Berkeley Objects (ABO) for footwear and bags.**

- GLAMI-1M is published by its owner (Inspigroup s.r.o., the GLAMI aggregator) under Apache-2.0 on Zenodo,
  GitHub and Hugging Face. About 1.1M fashion products, 191 categories, 13 countries including Spain (`es`).
  It is the only large fashion product-image set found with an explicit permissive licence from the
  publisher. It has no brand, price or product URL fields, and no Italy or Japan.
- ABO is CC BY 4.0 ("credit ... to Amazon.com"). Its fashion part is narrow: shoes, boots and sandals
  (~16.8k listings), handbags (792), hats (655), backpacks (258), eyewear and sunglasses (90). No tops, pants,
  dresses or outerwear. It has brand, colour and country (ES 4,523, IT 3,938, JP 3,727 listings).
- Keep Myntra only for internal comparison with earlier results. The Kaggle page says MIT, but the
  uploader's own text says the data was "waiting to be scraped"; no Myntra permission was found.

**Track 2, a real rights-cleared catalog for Spain, Italy and Japan: affiliate feeds plus written consent,
then direct brand feeds.**

- Europe: join Awin (pan-European, Berlin entity AWIN AG; Spanish fashion advertisers are on it, for example
  Bimba y Lola). Feeds carry images, deep links, prices and names. But Awin's licence only covers publishing
  the materials "without modification ... to market" the advertiser, and data may be used "only for the
  purpose of this Agreement". Storing embeddings and a visual-search index is not clearly covered, so get
  written consent from Awin and from each advertiser before indexing.
- Japan: the Yahoo! Shopping item search API v3 is free with a Client ID and returns images up to 600 px,
  price, brand, category and product URL (no colour field). The terms on caching, keeping an index and
  commercial use are ambiguous (section 3.4); ask LY Corporation in writing before building on it.
- In parallel, approach 2 to 3 brands directly for their product feed under a short written licence that
  names visual search and embeddings. This is the cleanest route and also the only realistic source of
  street-to-shop pairs we would own.
- Rule out Amazon (images may not be cached; use for ML models forbidden) and eBay (use for ML forbidden;
  eBay owns content "derived" from its content; Browse API is partner-only).

## 2. Comparison table

| Option | Type | Access and cost | What is allowed | Size and regional fit | Fit to our 12 classes | Effort | Main risk |
|---|---|---|---|---|---|---|---|
| GLAMI-1M | Dataset (Zenodo) | Free download, 11 GB (228x298) or 54 GB (800x800) | Apache-2.0 (Zenodo record, repo, HF card); commercial use not excluded | ~1.1M items, 13 countries incl. Spain; no IT/JP | 191 categories incl. 15 shoe types; mapping needed | Low | Images come from partner shops; whether the publisher could license them is unverified |
| ABO | Dataset (S3) | Free, metadata 83 MB, images 3 GB (256 px) or 110 GB | CC BY 4.0, attribution to Amazon.com | 147,702 products; listings tagged ES/IT/JP | Footwear, bag, headwear, sunglasses only | Low | Too few garments; most listings are phone cases |
| Myntra (Kaggle) | Dataset | Free, Kaggle account, 15.7 GB | Kaggle page says MIT; source says scraped | 44k, India only | Good (current mapping) | None (in use) | Uploader likely had no right to license Myntra images |
| DeepFashion (In-shop, Consumer-to-shop) | Dataset | Signed release agreement | "non-commercial research purposes only" | Images "obtained from the Internet" (project page) | Good | Medium | No commercial use, no redistribution |
| DeepFashion2 | Dataset with shop/consumer pairs | Google form for zip password | Unverified (no licence in repo; terms behind form) | 491k images, 873k commercial-consumer pairs | Good | Medium | Terms unknown until the form is read |
| Fashionpedia | Street images + annotations | Free (CVDF) | Annotations CC BY 4.0; images under Flickr, Unsplash, Pexels etc. terms | ~48k images | Street queries, not a catalog | Low | Per-image licences vary |
| Street2Shop | Dataset with street-shop pairs | Homepage returns 404 | Unverified | 404k shop, 20k street photos, 39k matches (paper) | Good | High | Not obtainable from the official page |
| H&M (Kaggle competition) | Dataset | Kaggle account, accept rules | Unverified (rules page needs login) | Size not checked; H&M assortment | Good | Low | Competition data is usually non-commercial |
| Marqo HF re-uploads (KAGL, fashion200k, GS-10M, deepfashion-inshop, polyvore) | Re-hosted datasets | Free | Uploader licence tags only (MIT, Apache-2.0 or none) | Various | Various | Low | Tags do not override the original rights |
| Awin | Affiliate network feeds | Free publisher sign-up, per-advertiser approval | Publish materials unmodified to market the advertiser; remove on request | Pan-European incl. ES, IT | Advertiser-dependent; fashion feeds have category, colour, brand, price | Medium | Embeddings and an index not clearly permitted |
| Yahoo! Shopping API v3 | Official API, Japan | Free Client ID; 1 query/s | Ambiguous: no caching clause found; software rules restrict commercial use | Japan, very large | Genre categories; brand, price, URL; no colour field | Medium | Retention and commercial-use terms unclear |
| Direct brand feed | Bilateral licence | Negotiation | Whatever the licence says | Chosen brands | Chosen | High | Slow; few brands at first |
| Amazon Creators API / PA-API | Affiliate API | Associates account, qualifying sales | Images: no caching; no ML use | Global | Good | Medium | Forbidden for our use |
| eBay Browse API | Partner API | Partner Network application, contract | No ML; eBay owns derived content | Global incl. ES, IT | Mixed, much second-hand | High | Forbidden for our use |
| Common Crawl / WDC product corpus | Web extraction | Free | CC grants access only; third-party rights stay; WDC corpus has no images | 26M offers (LSPC v2) | Text only | High | No image rights at all |

## 3. Evidence for the top four options

### 3.1 GLAMI-1M

- Zenodo record 7326406 (API, read 2026-12-03): licence `apache2.0`, access `open`, published 2022-11-16.
  <https://zenodo.org/records/7326406>
- Repository <https://github.com/glami/glami-1m>: `LICENSE` is the Apache License 2.0; `NOTICE`: "GLAMI-1M
  Copyright 2022 and onwards Inspigroup s.r.o." Hugging Face card <https://huggingface.co/datasets/glami/glami-1m>:
  `license: apache-2.0`; "1.1 million fashion items, 968 thousand unique images ... 13 languages, mostly
  European ... 191 fine-grained categories".
- `load_dataset.py` lists the countries: cz, sk, ro, gr, si, hu, hr, **es**, lt, lv, tr, ee, bg. Fields
  returned: item id, image id, name, description, geo, category, category name, label source, image file.
- Not stated anywhere read: whether the licence was meant to cover the shop images, brand, price or URLs.
  Image style (packshot or on-model) was not measured.

### 3.2 Amazon Berkeley Objects

- <https://amazon-berkeley-objects.s3.amazonaws.com/index.html> and `LICENSE-CC-BY-4.0.txt` inside
  `abo-listings.tar`: "This work is licensed under the Creative Commons Attribution 4.0 International Public
  License (CC BY 4.0)." Credit goes to "Amazon.com".
- Counted from the listings metadata (147,702 products, 147,127 with a main image): SHOES 12,965, BOOT 2,009,
  SANDAL 1,845, HANDBAG 792, HAT 655, BACKPACK 258, EYEWEAR 72, SUNGLASSES 18, NECKTIE 2; CELLULAR_PHONE_CASE
  64,853. Countries: IN 76,442, US 24,799, ES 4,523, IT 3,938, JP 3,727 (all product types). Fields include
  brand, color, item_name, product_type, country, marketplace.

### 3.3 Awin (publisher side)

- Awin Ltd Standard Terms for Publishers, August 2025 (PDF linked from <https://www.awin.com/gb/publisher-terms>):
  - Definition: "'Advertiser Materials' means any trade marks, advertising content, images, text, video,
    data or other material provided by or on behalf of an Advertiser".
  - 10.1: Awin grants "a revocable, non-exclusive, non-transferable, royalty-free, worldwide sublicence to
    publish Advertiser Materials, without modification, on the Publisher Service in the Promotional Spaces
    to the extent necessary to enable the Publisher to market the respective Advertiser and its Products".
  - 10.7: "The Publisher shall use information and data obtained from and in connection with participating
    in the Network only for the purpose of this Agreement. Uses for any other purpose, or disclosure of such
    information and data are prohibited."
  - 4.2: advertisers may set their own Programme Terms and change them "at any time". 4.6: remove materials
    "immediately on request of either the Advertiser or Awin". 15.2.1: on termination, remove all materials.
- A search result (not read in full) says updated publisher terms take effect 2026-11-24; re-read them.
- Reading: showing product images that link to the shop fits "market the advertiser". Computing and keeping
  embeddings is not addressed; it may count as modification or another purpose. Ask in writing.

### 3.4 Yahoo! Shopping item search API v3 (Japan)

- API page <https://developer.yahoo.co.jp/webapi/shopping/v3/itemsearch.html>: `appid` (Client ID) required;
  images 76 to 600 px via `image_size`; fields include price, brand, genre category, product URL; "1クエリー/秒"
  (1 query per second), HTTP 429 above it. No colour field.
- The page links its 利用約款 (terms) to <https://developer.yahoo.co.jp/webapi/shopping/api_contract.html>,
  which is titled the **seller** (出店) API terms (enacted 2014-03-12). Its art. 10 says users keep no
  information received through the seller API, except what LY instructs them to keep. Whether this applies to
  item search is ambiguous.
- Developer guideline <https://developer.yahoo.co.jp/guideline/> applies the LY common terms, chapter 2
  (software rules) <https://www.lycorp.co.jp/ja/company/terms/> (revised 2025-02-03). Its 3(3) prohibits
  "対価を受ける目的でソフトウェアまたは開発ソフトウェアを自ら利用し、または第三者に利用させること" (using the
  software or developed software for consideration, or letting third parties do so). A separate help article
  on commercial use (support.yahoo-net.jp, H000011080) needs JavaScript and could not be read.
- No clause on caching images, storing embeddings or machine learning was found. Images belong to the shops.

### Ruled out, with the clauses

- Amazon Associates programme policies <https://affiliate-program.amazon.com/help/operating/policies>
  (read via a fetch tool, so treat the quotes as near-verbatim): IP licence 2(h) "You will not store or cache
  Product Advertising Content consisting of an image" (links to images up to 24 hours); 1: may not use Program
  Content to "develop or improve ... machine learning models or related technology"; 2(e): no use "in the
  direct training or fine-tuning of a machine learning and/or foundational model" without written approval.
  PA-API 5 is deprecated in favour of the Creators API (date unverified, 2026).
- eBay API License Agreement (read at <https://www.edp.ebay.com/join/api-license-agreement>; the
  developer.ebay.com copy returned an error): developers may not "Use eBay Content ... to train algorithms,
  conduct machine learning, develop synthetic data sets, train large learning models, and/or train artificial
  intelligence systems"; eBay "shall own any content created or derived therefrom". Buy APIs page
  <https://developer.ebay.com/api-docs/buy/buy-requirements.html>: "The use of eBay's Buy APIs in production is
  intended for eBay partners only."
- DeepFashion <https://mmlab.ie.cuhk.edu.hk/projects/DeepFashion.html>: "available for non-commercial research
  purposes only ... You agree not to further copy, publish or distribute any portion". Usable for internal
  research evaluation only.
- Common Crawl terms <https://commoncrawl.org/terms-of-use>: crawled content "may be subject to separate terms
  of use ... from the owners"; users must respect third-party copyright; "use of Crawled Content in connection
  with artificial intelligence, machine learning" is listed under the user's indemnity. WDC Large-Scale Product
  Corpus v2 <https://webdatacommons.org/largescaleproductcorpus/v2/index.html>: no image fields, no licence
  stated. Fashionpedia terms <https://fashionpedia.github.io/home/data_license.html>: "The Fashionpedia does not
  own the copyright of the images."

## 4. What could not be verified

- **Kaggle rules for H&M Personalized Fashion Recommendations**: the rules page and API need a login. Only a
  secondary source (RelBench, which lists its derived `rel-hm` as non-commercial) was seen. Unverified.
- **DeepFashion2 terms**: the zip password comes from a Google form that was not submitted. Unverified.
- **Street2Shop**: the homepage (tamaraberg.com/street2shop) returns HTTP 404. Licence unverified.
- **GLAMI-1M image provenance**: Apache-2.0 is stated by the publisher, but whether the partner shops'
  images could be relicensed is not addressed anywhere. Not a guess either way.
- **Myntra's own terms**: Myntra was not asked and its site terms were not read. Kaggle "MIT" is the uploader's
  claim.
- **Marqo re-uploads**: tags read from the Hugging Face API (KAGL MIT, fashion200k Apache-2.0, GS-10M
  Apache-2.0, deepfashion-inshop and iMaterialist none). Original rights of the images: unverified.
- **Fashion200k, Polyvore, iMaterialist (Kaggle FGVC)**: only code licences seen (Polyvore repo Apache-2.0,
  type-aware Polyvore repo BSD-3); image rights unverified.
- **Yahoo! Shopping**: caching, index retention, ML and commercial use not settled (see 3.4); the
  commercial-use help article could not be read.
- **Rakuten**: the old `webservice.rakuten.co.jp` returned HTTP 503 here too. Blog posts (not official) say the
  old Rakuten Web Service API was retired in 2026 and replaced by `openapi.rakuten.co.jp` with new app
  registration, an `accessKey` and a required `Referer` header. If true, that explains the owner's 503 and the
  API may be usable after re-registering. Official page unreadable; unverified.
- **Rakuten Advertising, CJ, Impact**: no clause on images, caching or ML found; agreements not read in full.
- **ValueCommerce product API (Japan)**: terms not found.
- **Zalando, ASOS, Farfetch, Mango, El Corte Inglés, Inditex/Zara, Shein, ZOZOTOWN, Rakuten Fashion, Mercari**:
  no official public product API or feed terms were found for visual search. Zalando's partner pages are for
  sellers; a "Lounge by Zalando CH" programme exists on Awin. Whether Mango, El Corte Inglés, ASOS, Farfetch
  or Zalando run Awin, Rakuten Advertising or CJ programmes in Spain or Italy is unverified. No evidence of
  any route for Inditex, ZOZOTOWN or Mercari other than scraping, which is not proposed.
- **Amazon Creators API** retirement dates and sales thresholds: only secondary sources; unverified.

## 5. Next steps for the owner, in order

1. Download GLAMI-1M (228x298, 11 GB) from Zenodo record 7326406 and map its 191 categories to our 12
   classes; run the embedder evaluation on it next to Myntra. Keep the Apache-2.0 notice and cite the paper.
2. Download ABO listings and the 256 px images (3 GB); use footwear, bag, headwear and sunglasses items as a
   second, attributed catalog. Add the line "Amazon Berkeley Objects (c) Amazon.com, CC BY 4.0" to any demo.
3. Email GLAMI (Inspigroup s.r.o.) to confirm that Apache-2.0 covers the product images for a public visual
   search demo, and ask whether they offer partner feeds with brand, price and URL for Spain.
4. Register as an Awin publisher (free). Apply to fashion advertisers in Spain and Italy. Before indexing, email
   Awin publisher support asking whether computing and keeping image embeddings and showing results that link
   to the shop is allowed under clauses 10.1 and 10.7, and get each advertiser's written consent.
5. Register a Yahoo! JAPAN Client ID and email LY Corporation developer support asking: may item-search images
   and metadata be cached, embedded and kept in an index, for how long, and is a commercial service allowed.
6. Check whether the new Rakuten API (`openapi.rakuten.co.jp`) exists and accepts a new registration; if so,
   read its terms with the same questions.
7. Contact 2 or 3 Spanish, Italian or Japanese brands for a direct feed licence that names visual search,
   embeddings and retention, and ask for a small set of on-model or street photos linked to SKUs (pairs for
   bead `6jn`).
8. Submit the DeepFashion2 form and read its terms; if research-only, use it for internal fine-tuning
   experiments only and record that the resulting weights are research-only too.
9. Have a lawyer review the chosen route before any commercial launch.
