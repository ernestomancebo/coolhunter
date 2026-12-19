# Seasonal Colour Analysis Refinement Implementation Plan

**Goal.** Refine the existing twelve palettes, rank specific shades in the Finder and evaluate the season classifier before changing thresholds.

**Architecture.** The API holds the canonical colour registry, the web swatches are generated from it, and both the Finder and clash check use a pure shared palette matching function. Offline evaluation consumes the existing region samples and optionally independent reference labels.

**Spec.** [Seasonal colour analysis research and validation protocol](../../research/seasonal-colour-refinement.md).

## Tasks

- [x] Review all twelve palettes against hue, value and chroma. Create original differentiated colour samples and preserve five fashion neutrals per season.
- [x] Create a canonical registry with specific merchant aliases, generate the web mapping and test palette coverage and dimensional relationships.
- [x] Resolve named shades with whole-phrase matching and explicit HEX values through CIELAB distance. Unrecognized and broad labels remain uncertain.
- [x] Rank products using the displayed variant's colour and preserve explicit shopper requests and size priority. Share the decision with colour clash detection.
- [x] Add an offline evaluation harness, synthetic measurement probes and independent-label metrics. Document a consented validation dataset protocol.
- [x] Verify API, imports, web tests, lint and production build. Review the palette visually. The default Turbopack build could not bind a local worker port in this environment. The webpack production build completed.
- [ ] Open a stacked PR against the onboarding branch.

The current classifier thresholds remain in use until a labelled evaluation supports changes. The separate personal style quiz will use the colour registry and shade-aware Finder ranking when its profile fact is implemented.
