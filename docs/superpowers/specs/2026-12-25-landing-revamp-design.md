# Landing page revamp: design

Status: draft for approval. Date: 2026-12-25. Scope: `apps/web` landing (`app/page.tsx`) only; no API change.

## Intent and why

A visitor who lands on coolhunter.app today cannot tell what they get. The hero is a photo and one sentence, "What to expect" is three lines of text, and the strongest part of the product, the game-like profile, never appears. The live copy is also stale: it says clothes search is "Coming soon" when it is switched on in production, and it never mentions the style quiz or the fragrance picks.

This revamp lets a visitor understand the product in the first screen and see more than a chat: a short example conversation, a taste test they can try, and a real look at My Profile.

## Goals

- First screen answers "what do I get?" in five seconds.
- The visitor sees three things: the chat with reasons, the profile game, and My Profile itself.
- Every claim on the page is true in production today, or labelled as coming.
- The waitlist stays the one call to action.

## Non-goals

- New features, a pricing page, or changing how sign-up works (Clerk waitlist, restricted sign-up).
- Replacing the hero photo carousel (kept as the opening image unless the builder finds it fights the demo).
- Streaks, XP, badges, or greyed-out milestone cards (ruled out in the app; the same rule holds here).

## Anti-goals

- Promising what is not live: reading outfit photos, closet cleanup, outfit builder, shopping advisor.
- Fabricated proof: no invented stats, reviews, prices as fact, or real product data.
- A screenshot that shows a real person's data.

## Constraints

- Next.js 16, Tailwind v4 tokens, `motion/react` with reduced motion respected, system font stack.
- Shopify's terms forbid redistributing catalog data (ADR 0017), so demo products are invented and labelled "Example". Real fragrance data would need the 10ML credit, so the demo avoids it.
- Real reason strings only (ADR 0020): a liked colour or material, a style archetype, a palette shade. No stock, no budget, no score, no "avoid" colours.
- Fragrance cards have no price (name, house, concentration, reasons).
- The taste test stores nothing until sign-up. Any claim on it ("nothing is saved") must be true.
- Privacy copy must match `/privacy`.

## Approaches

1. **A, corrected:** headline plus an example chat. Clear result, but the game is easy to miss.
2. **B, corrected:** taste test as the hero. Sells the game, but shows no result above the fold.
3. **One page with both (chosen):** headline and a looping chat demo on the first screen, the taste test directly under it, then a real My Profile capture, "Today / Next", privacy and the waitlist. Costs the most and gives the longest page. It answers the question first and shows how the product knows you.

## Design

Sections, top to bottom:

1. **Hero.** "Tell it once. Shop like it knows you." One line: Coolhunter remembers your sizes, colours and taste, then searches shops that deliver to you and says why each piece fits. Primary "Join the waitlist"; secondary "See how it works". Right side: the example chat, looping through three conversations (a jacket, your colours, a perfume), each result card showing up to three real-shape reasons, labelled "Example conversation". The chips from the app's starter prompts switch between them.
2. **"Now it learns you."** The taste test: palette, size, scent family. A preview card reads `Your profile · N of 3 picked`, and says that joining adds gender, style and a selfie colour study. Copy promises only what is true: nothing is saved until you join.
3. **"See what it knows."** A real My Profile capture (below) with three callouts: every part is optional, you can change anything, or just tell it in the chat. The six parts are named: gender, sizes, colour palette, style, fragrance, country and currency.
4. **"Today / Next".** Today: profile, colour study, style quiz, fragrance quiz, search for clothes and perfumes in your own words. Next: closet cleanup, outfit builder, shopping advisor, as a plain list, no disabled cards.
5. **Privacy.** The four claims already on the live page, plus "skip any step". Links to `/privacy`.
6. **Closing waitlist call to action,** footer unchanged.

### The My Profile capture

A real capture of the shipped My Profile page, not a drawing. It must not show a real account. Decision (my call): render the real profile components against a fixed demo profile in a development-only route, then capture it once at 2x as a WebP (light and dark are both fine; match the page's dark theme) and commit it under `public/landing/`. Demo profile: a made-up first name, female or male not stated in copy, sizes in two classes, season Warm autumn, style and fragrance filled, country and currency set, so the strip reads `Your profile · 6 of 6`, with one part left open (colour palette) so the "Next" button shows. Alt text describes the page. The route is not linked and not built into production. Recapture when My Profile changes.

### Wording changes to the live page

| Today | Change |
|---|---|
| "Clothes that match you … Coming soon." | Live: "Ask for a garment in your own words and get pieces from shops that deliver to you, with your size, colours and taste applied." |
| "What to expect" has three items | Add the style quiz and the fragrance picks; keep the selfie and privacy lines |
| Hero "Get results that match you, always." | Keep as the sub-line or the meta description |
| Meta description says only "Join the waitlist" | Add what it does |

Claims I verified and keep: never trained on your data and never sold; the selfie is measured on our server, never sent to an AI model, deleted at once; chat answered by zero-data-retention models; "forget me" deletes everything. Claims removed: reading outfit photos, "Free to join", "six short quizzes", "avoid" colours, stock and budget reasons, fragrance prices.

## Delivery

Two PRs, both `feat(web)`: (1) hero with the example chat, wording fixes and the capture section, (2) the taste test. Tests: static markup for copy that must stay true (no "Coming soon", no outfit-photo claim, the real reason shapes), plus a browser check at 320, 390 and 1280 widths, reduced motion, and keyboard use of the demo chips and the taste test.

## Left to the builder

Spacing, the carousel-versus-demo layout at desktop widths, loop timing, and how the dev-only fixture route is excluded from production builds.

## Open for approval

- Copy above, especially the new hero sentence and "Now it learns you."
- Whether the hero photo carousel stays.
- The demo profile's first name and the capture's theme (dark by default).
