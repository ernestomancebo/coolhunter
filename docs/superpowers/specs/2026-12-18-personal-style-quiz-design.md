# Personal style discovery quiz

Status: approved design, separate implementation.

## Intent

Help shoppers discover their clothing style through a game-like, full-screen quiz launched from My Profile. The confirmed result informs the Stylist's recommendations and the Finder's ranking.

The seven archetypes are inspired by [Universal Style](https://imageinstitute.com/image-career-development/programs/universal-style/). The [2023 hybrid style framework](https://doi.org/10.1186/s40691-023-00338-8) and [2025 clothing preference study](https://doi.org/10.1037/aca0000766) support capturing combinations of style affinities and garment preferences. The quiz, photography and scoring are original product designs. Scores describe selected affinities.

## Questions

| Archetype | Desired appearance | Silhouette | Details |
|---|---|---|---|
| Sporty | Relaxed | Loose and comfortable | Functional |
| Classic | Timeless | Tailored | Traditional patterns |
| Elegant | Sophisticated | Refined and clean | Understated finishes |
| Romantic | Soft | Flowing | Lace and florals |
| Creative | Original | Unconventional | Eclectic patterns |
| Dramatic | Striking | Sculptural | Studs and metallic hardware |
| Magnetic | Glamorous | Fitted | Sheer fabrics and satin |

The quiz has eight questions. Questions 1–4 are required, each with one to three selections. Questions 5–8 permit zero to three selections.

1. Desired appearance, with editorial photographs representing each archetype.
2. Favourite outfits, with full-body editorial photographs, one per archetype.
3. Preferred silhouettes, with photographs.
4. Favourite garment details, with detail photographs.
5. Favourite colours, with black and dark tones, neutral, earthy, pastel, vibrant and jewel tones as swatches.
6. Materials, with leather, denim, cotton, linen, wool, cashmere, silk and satin, velvet, lace and technical fabrics as fabric photographs.
7. Aesthetics, with minimalist, streetwear, gothic, punk/rock, bohemian, preppy, vintage, quiet luxury, athleisure and avant-garde moodboards.
8. Things to avoid, with selectable colour, material, silhouette and aesthetic preferences.

Each required question contributes 25% of the score, divided equally between selected archetypes. Optional answers add explicit shopping preferences. Show all seven scores, retaining ties as equal affinities. Score deterministically on the server.

## Experience

Add a dedicated authenticated `/profile/style-quiz` screen with animated progress and card selections, reusing onboarding Motion presets and reduced-motion behavior. Use original editorial fashion photography with diverse models, consistent framing and distinguishable outfits. Each screen shows the selection counter and Next is enabled when the minimum selection requirement is met. Optional questions can be skipped. Support Back and Exit.

See [fashion photography sourcing research](../../research/style-quiz-photography.md) for commercially licensed photo collections, model release requirements, original imagery options and asset distribution permissions.

The result reveal displays the primary and secondary style affinities, all seven scores, and selected preferences. The shopper may review answers, confirm or exit. My Profile shows a My Style row with the confirmed summary and a retake action. Confirmation replaces the previous result atomically. Exiting leaves the prior confirmed result in place.

## API and profile

Store a `personal_style` fact with quiz version, confirmed answers, confirmation timestamp, derived affinities and preferred/avoided details. Existing profiles can omit this fact. The quiz is independent of first-run onboarding.

Under `/v1/profile/style-quiz`, with equivalent authenticated web proxies:

- GET returns the quiz definition.
- POST `/preview` validates and calculates the result.
- PUT confirms and saves the result.
- DELETE clears the result.

Reuse the store-backed profile and existing forget-me behavior. Update privacy disclosures.

## Recommendation behavior

The Stylist uses style affinities and preferences for open-ended recommendations and similar-style searches. The Finder uses deterministic matching against product titles and variant attributes for both similar and exact garment searches. Explicit shopper requests, size fit and seasonal palette guidance retain priority. Style affinity adjusts the order of otherwise eligible exact matches. No extra inference call is required.

Seasonal colour harmony and liked or avoided colours remain distinct profile facts. The colour registry and shade-aware Finder ranking support the quiz's future integration.

## Acceptance

Verify selection limits, duplicate and invalid identifiers, equal question weighting, ties, all-one-archetype 100% score, confirmed profile persistence, cancellation and retake, use in agent context, search precedence, backward compatibility and forget-me deletion.
