# Seasonal colour analysis

## Basis

Albert Munsell described hue, value and chroma as independent dimensions in [A Color Notation (1905)](https://www.gutenberg.org/ebooks/26054). Carole Jackson popularized four-season personal colour analysis in [Color Me Beautiful](https://www.penguinrandomhouse.com/books/85864/color-me-beautiful-by-carole-jackson/). The [SciART 12-tone system](https://chrysaliscolor.com/the-system/) developed by Kathryn Kalisz uses all three dimensions and blends neighbouring seasons.

The twelve descriptions and wardrobe foundation colours draw on [Spicemarket Colour's seasonal guides](https://www.spicemarketcolour.com.au/12-palettes-12-seasons), [the hue, value and chroma overview](https://chrysaliscolor.com/hue-value-chroma/) and [True Colour International's fashion neutrals guidance](https://truecolour.com.au/certified-12-tones/im-struggling-to-pick-out-my-fashion-neutrals-help/). The registry contains original sRGB approximations for a shopping UI. No proprietary palette or universal numerical boundary is reproduced.

| Season | Colour characteristics | Refinement |
|---|---|---|
| Light Spring | High value, warm-neutral | Warm spring mint and light periwinkle |
| Warm Spring | Warm hue, clear | Coral, apricot and grass green |
| Bright Spring | Very high chroma, warm-neutral | Vivid spring green, warm pink and golden lime |
| Light Summer | High value, cool-neutral | Cool mint and rose |
| Cool Summer | Cool hue, moderate chroma | Cool teal and a distinct raspberry |
| Soft Summer | Low chroma, cool-neutral | Cool sage, cocoa and dusty blue |
| Soft Autumn | Low chroma, warm-neutral | Muted olive, rust, teal, terracotta and dusty salmon |
| Warm Autumn | Warm hue, moderate-to-rich chroma | Ochre, warm rust, burnt orange and moss |
| Deep Autumn | Low value, warm-neutral | Warm burgundy, deep moss, dark bronze and deep ochre |
| Deep Winter | Low value, cool-neutral | Black cherry, deep emerald and sapphire, gunmetal neutral |
| Cool Winter | Cool hue, clear | Cool emerald, sapphire and cool navy |
| Bright Winter | Very high chroma, cool-neutral | Vivid emerald and sharp taupe neutral |

The API registry is authoritative. Run `uv run --locked python scripts/generate_colour_swatches.py` after editing it. The checked-in web mapping supports both the profile and legacy chat swatch rendering. Palette names are derived from a saved season, so older confirmed seasons automatically receive the revised colour list.

## Research and limitations

- [Perrett & Sprengelmeyer, 2021](https://doi.org/10.1177/20416695211053361) found consistent garment colour judgments for fair and tanned White female faces in two experiments.
- [Perrett, 2023](https://doi.org/10.1037/aca0000626) found iris colour had more influence than skin colour in experiments using manipulated face images.
- [Kawase et al., 2026](https://doi.org/10.25538/tct.v2i1.8733) predicted yellow/blue lipstick categories with 82% accuracy and four-season labels with 65% accuracy using 1,193 lipstick samples labelled by five influencers. The study concerns label consistency, not a validated classifier of people.
- [CIE L*a*b*](https://cie.co.at/eilvterm/17-23-076) defines our numerical colour coordinates. The existing CIELAB conversion supports approximate perceptual colour differences.

These studies support measuring colour relationships, while independently validated thresholds for the twelve seasons remain unavailable. Swatch matching uses the nearest registered CIELAB colour within 12 CIE76 units as a conservative engineering heuristic. General colour-family words and unrecognized merchant labels are uncertain. A definite clash is reported only for a resolved shade outside the saved palette.

## Season classifier evaluation

Run the repeatable, offline baseline:

```sh
uv run --locked python scripts/evaluate_colour_study.py
```

The six synthetic cases probe repeat measurements, lighting, white-reference removal, iris changes, hair changes and skin colour changes. The latter three are counterfactual feature perturbations, excluded from same-subject repeatability. Results report changes for each perturbation and agreement across same-subject variants. Synthetic cases have no reference labels and therefore no accuracy or macro F1.

For reference-labelled samples, supply a JSON array with anonymous case IDs, measured RGB regions, study answers, independent season labels and optional measurement variants:

```json
[
  {
    "id": "anonymous-001",
    "samples": {
      "skin": [0.87, 0.70, 0.58],
      "hair": [0.25, 0.17, 0.12],
      "iris": [0.35, 0.28, 0.20],
      "image_mean": [0.5, 0.5, 0.5],
      "paper": [0.95, 0.95, 0.95]
    },
    "answers": {"jewellery": "unsure", "tan": "unsure"},
    "expected_season": "Warm Autumn",
    "variants": []
  }
]
```

This is an illustrative format, with no reference judgement implied by the example values.

```sh
uv run --locked python scripts/evaluate_colour_study.py --input /path/to/consented-samples.json
```

Collect explicitly consented examples covering all twelve seasons and a diversity of skin, hair and eye colour. Use independent professional draping assessments and record disagreement between assessors before assigning a reference label. Keep repeat photos for a person in the same data split. Use an untouched held-out set when evaluating any threshold change. Report class coverage, the twelve-by-twelve confusion matrix, macro F1 over observed true or predicted classes and same-subject repeatability. Retain only anonymized region measurements for this offline evaluation and store the evaluation dataset outside source control.

Current thresholds in `domain/colour.py` (skin hue 50°/58°, lightness 35/58, chroma 17, contrast 25/45) remain the initial engineering choices. The evaluation harness provides a baseline for evidence-led revision. A new set of thresholds requires improved held-out performance and a review of repeatability across complexion groups.

## Personal style integration

The confirmed season describes suggested colour harmony. The planned personal style quiz supplies actual colour preferences and dislikes. The Stylist should prioritize stated shopping requests and use both facts as context, while the Finder's shade-aware ranking remains a soft preference.
