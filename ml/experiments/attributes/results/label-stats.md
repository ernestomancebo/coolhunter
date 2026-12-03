# Attribute labels: Myntra catalog statistics

Written by `ml/experiments/attributes/attribute_labels.py` from the style JSONs (metadata only). Design: `docs/superpowers/specs/2026-12-03-attributes-design.md`.

Style JSONs: 44446; unreadable: 0; records: 44446; in our 12 classes: 31135 (with an image file: 31131).

## Splits

Seed `attributes-v1`, shares train 70%, val 15%, test 15% by group (article type + product name without colour words).

| split | items | items in our classes | groups | groups in our classes |
|---|---|---|---|---|
| train | 31080 | 21964 | 13351 | 9263 |
| val | 6405 | 4360 | 2774 | 1896 |
| test | 6961 | 4811 | 2873 | 1959 |

Groups: 18998 (13118 in our classes); single-item groups: 13234; largest: 179, 132, 131, 127, 119; groups spanning more than one split: 0.

| class | items | train | val | test | groups |
|---|---|---|---|---|---|
| bag | 3001 | 2194 | 329 | 478 | 1122 |
| belt | 813 | 572 | 90 | 151 | 302 |
| footwear | 9234 | 6368 | 1345 | 1521 | 4299 |
| outer | 310 | 228 | 56 | 26 | 186 |
| dress | 464 | 298 | 49 | 117 | 195 |
| sunglasses | 1073 | 847 | 116 | 110 | 332 |
| pants | 1892 | 1397 | 286 | 209 | 720 |
| top | 12843 | 8986 | 1931 | 1926 | 5302 |
| shorts | 581 | 417 | 78 | 86 | 299 |
| skirt | 128 | 101 | 8 | 19 | 82 |
| headwear | 286 | 205 | 45 | 36 | 158 |
| scarf/tie | 510 | 351 | 27 | 132 | 121 |

## Colour families

Items in our classes with a family: 31129 of 31135.

| family | items | share | raw values |
|---|---|---|---|
| black | 7178 | 23.1% | Black 7178 |
| white | 4139 | 13.3% | White 3833, Cream 190, Off White 116 |
| grey | 2469 | 7.9% | Grey 2257, Charcoal 151, Grey Melange 61 |
| navy | 1468 | 4.7% | Navy Blue 1468 |
| blue | 4056 | 13.0% | Blue 3929, Teal 90, Turquoise Blue 37 |
| green | 1829 | 5.9% | Green 1482, Olive 327, Sea Green 11, Fluorescent Green 5, Lime Green 4 |
| red | 2170 | 7.0% | Red 1808, Maroon 343, Burgundy 19 |
| pink | 1278 | 4.1% | Pink 1090, Peach 118, Magenta 70 |
| purple | 1238 | 4.0% | Purple 1144, Lavender 86, Mauve 8 |
| yellow | 692 | 2.2% | Yellow 640, Mustard 52 |
| orange | 361 | 1.2% | Orange 336, Rust 25 |
| brown | 2735 | 8.8% | Brown 2595, Tan 104, Coffee Brown 17, Mushroom Brown 11, Taupe 8 |
| beige | 665 | 2.1% | Beige 535, Khaki 126, Nude 3, Skin 1 |
| metallic | 687 | 2.2% | Gold 256, Silver 249, Bronze 58, Copper 52, Steel 39, Metallic 33 |
| multi | 164 | 0.5% | Multi 164 |

### Colour per class

Applies to: bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts, skirt, headwear, scarf/tie. Raw key(s): baseColour.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| bag | 3001 | 3001 | 100.0% | 40 | 15 | black | 27.2% | 2194/329/478 |
| belt | 813 | 813 | 100.0% | 28 | 15 | black | 40.2% | 572/90/151 |
| footwear | 9234 | 9234 | 100.0% | 40 | 15 | black | 31.8% | 6368/1345/1521 |
| outer | 310 | 310 | 100.0% | 21 | 13 | black | 32.9% | 228/56/26 |
| dress | 464 | 464 | 100.0% | 25 | 15 | black | 23.3% | 298/49/117 |
| sunglasses | 1073 | 1073 | 100.0% | 22 | 13 | black | 36.5% | 847/116/110 |
| pants | 1892 | 1886 | 99.7% | 33 | 14 | blue | 30.2% | 1396/283/207 |
| top | 12843 | 12843 | 100.0% | 38 | 15 | blue | 17.0% | 8986/1931/1926 |
| shorts | 581 | 581 | 100.0% | 23 | 14 | black | 23.9% | 417/78/86 |
| skirt | 128 | 128 | 100.0% | 20 | 14 | blue | 26.6% | 101/8/19 |
| headwear | 286 | 286 | 100.0% | 18 | 13 | black | 28.7% | 205/45/36 |
| scarf/tie | 510 | 510 | 100.0% | 28 | 15 | black | 19.0% | 351/27/132 |

| class | normalised values | top raw values |
|---|---|---|
| bag | black 816, brown 371, blue 298, red 258, green 223, grey 196, purple 160, pink 151 | Black 816, Brown 360, Blue 267, Red 207, Grey 190, Purple 148 |
| belt | black 327, brown 263, green 31, red 29, white 28, beige 24, blue 22, purple 21 | Black 327, Brown 248, Red 28, Beige 22, White 22, Purple 20 |
| footwear | black 2935, white 1553, brown 1437, grey 579, blue 574, red 438, metallic 412, green 298 | Black 2935, White 1532, Brown 1338, Grey 552, Blue 551, Red 381 |
| outer | black 102, blue 43, navy 31, grey 30, red 24, white 22, green 18, pink 11 | Black 102, Blue 42, Navy Blue 31, Grey 27, Red 20, White 18 |
| dress | black 108, blue 68, pink 67, white 64, purple 26, navy 26, red 25, grey 20 | Black 108, Blue 63, Pink 53, White 41, Navy Blue 26, Purple 22 |
| sunglasses | black 392, brown 256, metallic 179, grey 68, purple 45, blue 36, green 35, white 28 | Black 392, Brown 256, Grey 68, Gold 54, Purple 44, Steel 39 |
| pants | blue 569, black 428, grey 279, navy 179, beige 96, brown 84, white 67, green 63 | Blue 565, Black 428, Grey 219, Navy Blue 179, Brown 79, Beige 65 |
| top | blue 2185, white 2138, black 1730, red 1210, grey 1120, green 1087, purple 771, pink 759 | Blue 2127, White 1966, Black 1730, Grey 1028, Red 1014, Green 998 |
| shorts | black 139, blue 95, grey 77, navy 74, white 65, beige 27, green 24, red 21 | Black 139, Blue 95, Navy Blue 74, White 60, Grey 59, Beige 21 |
| skirt | blue 34, black 22, pink 15, grey 15, white 10, red 8, navy 8, brown 5 | Blue 33, Black 22, Pink 15, Grey 12, Red 8, Navy Blue 8 |
| headwear | black 82, blue 51, red 34, white 28, navy 26, grey 19, green 14, purple 10 | Black 82, Blue 50, Red 31, White 27, Navy Blue 26, Grey 19 |
| scarf/tie | black 97, blue 81, red 80, grey 48, purple 41, white 33, navy 26, brown 22 | Black 97, Blue 81, Grey 48, Red 46, Maroon 32, Purple 29 |

Raw values with no family (left unlabelled): none.

## pattern

Applies to: outer, dress, pants, top, shorts, skirt. Raw key(s): Pattern.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| outer | 310 | 239 | 77.1% | 4 | 4 | solid | 89.5% | 176/43/20 |
| dress | 464 | 432 | 93.1% | 5 | 5 | printed | 49.3% | 273/48/111 |
| pants | 1892 | 651 | 34.4% | 4 | 4 | solid | 86.0% | 439/124/88 |
| top | 12843 | 11151 | 86.8% | 8 | 5 | printed | 44.1% | 7779/1726/1646 |
| shorts | 581 | 466 | 80.2% | 5 | 5 | solid | 77.3% | 322/69/75 |
| skirt | 128 | 128 | 100.0% | 5 | 5 | solid | 55.5% | 101/8/19 |

| class | normalised values | top raw values |
|---|---|---|
| outer | solid 214, printed 19, striped 5, checked 1 | Solid 214, Printed 19, Striped 5, Checked 1 |
| dress | printed 213, solid 196, striped 13, checked 9, other 1 | Printed 213, Solid 196, Striped 13, Checked 9, Self Design 1 |
| pants | solid 560, striped 63, printed 15, checked 13 | Solid 560, Striped 63, Printed 15, Checked 13 |
| top | printed 4913, solid 2921, striped 1724, checked 1449, other 144 | Printed 4913, Solid 2921, Striped 1724, Checked 1449, Embellished 74, Self Design 53 |
| shorts | solid 360, checked 42, other 24, printed 23, striped 17 | Solid 360, Checked 42, Washed 24, Printed 23, Striped 17 |
| skirt | solid 71, printed 33, other 14, checked 6, striped 4 | Solid 71, Printed 33, Washed 14, Checked 6, Striped 4 |

Raw values with no family (left unlabelled): none.
Raw labels on classes where the attribute does not apply (dropped): bag 773, footwear 415, scarf/tie 161, belt 10, headwear 4.

## sleeve_length

Applies to: outer, dress, top. Raw key(s): Sleeve Length.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| outer | 310 | 217 | 70.0% | 4 | 4 | long | 79.3% | 161/36/20 |
| dress | 464 | 220 | 47.4% | 4 | 4 | sleeveless | 70.0% | 136/30/54 |
| top | 12843 | 11366 | 88.5% | 5 | 4 | short | 66.8% | 7923/1758/1685 |

| class | normalised values | top raw values |
|---|---|---|
| outer | long 172, sleeveless 33, short 6, three_quarter 6 | Long Sleeves 172, Sleeveless 33, Short Sleeves 6, Three-Quarter Sleeves 6 |
| dress | sleeveless 154, short 49, three_quarter 14, long 3 | Sleeveless 154, Short Sleeves 49, Three-Quarter Sleeves 14, Long Sleeves 3 |
| top | short 7593, long 2809, sleeveless 749, three_quarter 215 | Short Sleeves 7593, Long Sleeves 2809, Sleeveless 633, Three-Quarter Sleeves 215, No Sleeves 116 |

Raw values with no family (left unlabelled): none.
Raw labels on classes where the attribute does not apply (dropped): footwear 1.

## neck

Applies to: dress, top. Raw key(s): Neck, Collar.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| dress | 464 | 390 | 84.1% | 10 | 6 | round | 46.7% | 242/45/103 |
| top | 12843 | 10745 | 83.7% | 24 | 6 | round | 51.3% | 7480/1678/1587 |

| class | normalised values | top raw values |
|---|---|---|
| dress | round 182, bare_shoulder 77, v 75, other 49, collar 4, high 3 | Round Neck 182, V-Neck 75, Strapless 51, Boat Neck 26, Square Neck 23, Off-Shoulder 20 |
| top | round 5511, collar 4436, v 435, other 177, bare_shoulder 122, high 64 | Round Neck 5231, Spread Collar 2824, Polo Collar 1378, V-Neck 435, Scoop Neck 277, Mandarin Collar 132 |

Raw values with no family (left unlabelled): none.
Raw labels on classes where the attribute does not apply (dropped): outer 91, footwear 1.

## fit

Applies to: pants. Raw key(s): Fit.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| pants | 1892 | 819 | 43.3% | 10 | 3 | slim | 85.1% | 558/165/96 |

| class | normalised values | top raw values |
|---|---|---|
| pants | slim 697, regular 108, loose 14 | Slim Fit 579, Regular Fit 103, Skinny Fit 73, Super Skinny Fit 16, Tight Fit 15, Tapered Fit 14 |

Raw values with no family (left unlabelled): none.
Raw labels on classes where the attribute does not apply (dropped): top 9081, footwear 92, shorts 92, outer 1.

## length

Applies to: dress, skirt. Raw key(s): Length.

| class | items | labelled | coverage | raw values | normalised values | majority | majority share | labelled train/val/test |
|---|---|---|---|---|---|---|---|---|
| dress | 464 | 243 | 52.4% | 4 | 3 | knee | 50.2% | 147/32/64 |
| skirt | 128 | 65 | 50.8% | 4 | 4 | mini | 44.6% | 56/5/4 |

| class | normalised values | top raw values |
|---|---|---|
| dress | knee 122, mini 112, maxi 9 | Knee Length 122, Above Knee 90, Mini 22, Maxi 9 |
| skirt | mini 29, knee 23, midi 7, maxi 6 | Mini 29, Knee Length 23, Midi 7, Maxi 6 |

Raw values with no family (left unlabelled): none.
Raw labels on classes where the attribute does not apply (dropped): top 2279, outer 171, pants 97, shorts 25.

## Dropped candidates

Raw attribute keys not used for a class (outside the v1 scope), with their coverage in that class.

| key | class | labelled | coverage | top raw values |
|---|---|---|---|---|
| Pattern | bag | 773 | 25.8% | Self Design 549, Solid 194, Printed 19, Striped 8, Colourblocked 2 |
| Pattern | belt | 10 | 1.2% | Solid 10 |
| Pattern | footwear | 415 | 4.5% | Solid 377, Colourblocked 18, Printed 13, Textured 4, Striped 1 |
| Pattern | headwear | 4 | 1.4% | Solid 4 |
| Pattern | scarf/tie | 161 | 31.6% | Woven Design 61, Striped 33, Solid 30, Checked 21, Printed 10 |
| Sleeve Length | footwear | 1 | 0.0% | Long Sleeves 1 |
| Collar | footwear | 1 | 0.0% | Spread Collar 1 |
| Collar | outer | 91 | 29.4% | Hooded 54, Mock Collar 24, Spread Collar 8, Mandarin Collar 2, Stand Collar 1 |
| Fit | footwear | 92 | 1.0% | Skinny Fit 91, Regular Fit 1 |
| Fit | outer | 1 | 0.3% | Loose 1 |
| Fit | top | 9081 | 70.7% | Regular Fit 7797, Slim Fit 1281, Loose 2, Tailored Fit 1 |
| Fit | shorts | 92 | 15.8% | Regular Fit 61, Loose Fit 24, Slim Fit 6, Skinny Fit 1 |
| Length | outer | 171 | 55.2% | Crop 170, Regular 1 |
| Length | pants | 97 | 5.1% | Regular 49, Ankle Length 42, Three-Fourth Length 6 |
| Length | top | 2279 | 17.7% | Regular 2271, Longline 8 |
| Length | shorts | 25 | 4.3% | Knee Length 23, Above Knee 2 |
| Fabric | footwear | 1 | 0.0% | Cotton 1 |
| Fabric | outer | 245 | 79.0% | Polyester 119, Blended 56, Cotton 53, Nylon 8, Cotton Blend 5 |
| Fabric | dress | 414 | 89.2% | Cotton 190, Blended 89, Polyester 86, Viscose Rayon 33, Silk 7 |
| Fabric | pants | 1218 | 64.4% | Cotton 971, Polyester 132, Blended 90, Viscose Rayon 11, Nylon 4 |
| Fabric | top | 10547 | 82.1% | Cotton 7638, Blended 1699, Polyester 512, Synthetic 470, Viscose Rayon 158 |
| Fabric | shorts | 395 | 68.0% | Cotton 267, Polyester 124, Modal 3, Nylon 1 |
| Fabric | skirt | 85 | 66.4% | Cotton Blend 71, Polyester 7, Silk Blend 4, Linen 2, Viscose Rayon 1 |
| Fabric | scarf/tie | 139 | 27.3% | Microfiber 85, Silk 36, Cotton 10, Linen 4, Viscose Rayon 4 |
| Material | bag | 1593 | 53.1% | Synthetic Leather 796, Synthetic 259, Leather 142, Nylon 135, Polyester 130 |
| Material | belt | 230 | 28.3% | Leather 157, Synthetic 34, Synthetic Leather 27, Canvas 12 |
| Material | footwear | 2548 | 27.6% | Synthetic 769, Canvas 631, Leather 626, Synthetic Leather 180, Mesh 178 |
| Material | headwear | 202 | 70.6% | Cotton 124, Polyester 43, Synthetic 22, Acrylic 10, Cotton Canvas 3 |
| Print or Pattern Type | bag | 367 | 12.2% | Solid 276, Graphic 42, Colourblocked 23, Abstract 9, Other 8 |
| Print or Pattern Type | outer | 2 | 0.6% | Solid 2 |
| Print or Pattern Type | dress | 41 | 8.8% | Solid 33, Floral 6, Striped 1, Abstract 1 |
| Print or Pattern Type | pants | 11 | 0.6% | Solid 11 |
| Print or Pattern Type | top | 2219 | 17.3% | Solid 1051, Graphic 312, Floral 195, Typography 108, Abstract 106 |
| Print or Pattern Type | shorts | 9 | 1.5% | Solid 8, Washed 1 |
| Print or Pattern Type | skirt | 9 | 7.0% | Solid 9 |
| Surface Styling | bag | 92 | 3.1% | Contrast Detail 49, Embellished 36, Applique 4, Cut Work 1, Quilted 1 |
| Surface Styling | dress | 13 | 2.8% | Gathered or Pleated 4, Tie-Ups 3, Ruffles 2, Embroidered 2, Applique 1 |
| Surface Styling | top | 258 | 2.0% | Other 79, Chest Pocket 43, Pockets 34, Applique 25, Embroidered 20 |
| Sleeve Styling | dress | 40 | 8.6% | Regular Sleeves 25, No Sleeves 11, Shoulder Straps 3, Cap Sleeves 1 |
| Sleeve Styling | top | 2348 | 18.3% | Regular Sleeves 892, Cap Sleeves 523, No Sleeves 407, Puff Sleeves 157, Shoulder Straps 72 |
| Waist Rise | pants | 908 | 48.0% | Mid-Rise 407, High-Rise 286, Low-Rise 215 |
| Waist Rise | shorts | 462 | 79.5% | Mid-Rise 446, High-Rise 8, Low-Rise 8 |
| Ankle Height | footwear | 2288 | 24.8% | Regular 2016, Mid-Top 187, High-Top 85 |
| Lens Colour | sunglasses | 1053 | 98.1% | Clear 663, Brown 146, Black 97, Grey 72, Purple 31 |
| Type | bag | 890 | 29.7% | Shoulder Bag 563, Sling Bag 166, Handheld Bag 115, Tote Bag 41, Satchel 4 |
| Type | footwear | 3685 | 39.9% | Sandals 1273, Driving Shoes 1063, Sneakers 372, Loafers 368, Thong Flip-Flops 233 |
| Type | outer | 3 | 1.0% | Tailored Jacket 3 |
| Type | sunglasses | 1022 | 95.2% | Other Sunglasses 787, Aviator Sunglasses 79, Rectangle Sunglasses 65, Oval Sunglasses 39, Oversized Sunglasses 34 |
| Type | pants | 26 | 1.4% | Chinos 13, Regular Trousers 6, Formal Trousers 3, Regular 2, Cargos 1 |
| Type | top | 1575 | 12.3% | Regular 728, Fitted 200, Blouson 137, Shirt Style 101, A-Line 67 |
| Type | shorts | 38 | 6.5% | Regular Shorts 20, Sports Shorts 16, Denim Shorts 2 |
| Type | skirt | 67 | 52.3% | Flared 35, Pencil 15, A-Line 13, Peplum 2, Tulip 2 |
| Type | headwear | 5 | 1.7% | Baseball Cap 4, Sun Hat 1 |
| Occasion | bag | 1064 | 35.5% | Casual 998, Sports 65, Party 1 |
| Occasion | belt | 210 | 25.8% | Formal 171, Casual 39 |
| Occasion | footwear | 1848 | 20.0% | Casual 1008, Everyday 773, Party 20, Work 17, Daily 14 |
| Occasion | outer | 36 | 11.6% | Casual 28, Formal 8 |
| Occasion | dress | 250 | 53.9% | Casual 203, Party 45, Formal 2 |
| Occasion | pants | 597 | 31.6% | Casual 496, Sports 45, Formal 42, Party 8, Ethnic 6 |
| Occasion | top | 4798 | 37.4% | Casual 4369, Sports 198, Formal 140, Semiformal 67, Party 14 |
| Occasion | shorts | 129 | 22.2% | Casual 100, Sports 29 |
| Occasion | skirt | 82 | 64.1% | Casual 57, Formal 19, Party 4, Ethnic 2 |
| Occasion | headwear | 118 | 41.3% | Casual 107, Sports 10, Western 1 |
