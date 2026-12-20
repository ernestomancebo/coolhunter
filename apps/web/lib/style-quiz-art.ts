/** Which picture a style quiz option gets when it has no photo: an icon name, or a colour swatch. */

/** The icon that carries each option's meaning on questions 1 to 4: a Phosphor duotone, except Infinity (Tabler). */
const ICONS = {
  // How do you want to look? Each icon is the feeling itself.
  "appearance.sporty": "Sneaker", // relaxed
  "appearance.classic": "Infinity", // timeless
  "appearance.elegant": "Champagne", // sophisticated
  "appearance.romantic": "Feather", // soft
  "appearance.creative": "Sunglasses", // original
  "appearance.dramatic": "Lightning", // striking
  "appearance.magnetic": "SketchLogo", // glamorous
  // Which outfits do you love? A garment or accessory that says it.
  "outfit.sporty": "TShirt",
  "outfit.classic": "Watch",
  "outfit.elegant": "Jacket",
  "outfit.romantic": "Cloud",
  "outfit.creative": "Needle",
  "outfit.dramatic": "Fire",
  "outfit.magnetic": "Handbag",
  // Which silhouettes suit you? The shape or the way it moves.
  "silhouette.sporty": "Wind",
  "silhouette.classic": "Ruler",
  "silhouette.elegant": "Rectangle",
  "silhouette.romantic": "WaveSine",
  "silhouette.creative": "Shapes",
  "silhouette.dramatic": "Cube",
  "silhouette.magnetic": "UserFocus",
  // Which details catch your eye? The detail itself.
  "details.sporty": "Wrench",
  "details.classic": "GridFour",
  "details.elegant": "PaintRoller",
  "details.romantic": "Flower",
  "details.creative": "Confetti",
  "details.dramatic": "Nut",
  "details.magnetic": "Drop",
} as const;

export type QuizIcon = (typeof ICONS)[keyof typeof ICONS];

/** The icon for an `appearance.*`, `outfit.*`, `silhouette.*` or `details.*` option; null for any other id. */
export function quizIcon(optionId: string): QuizIcon | null {
  return (ICONS as Record<string, QuizIcon>)[optionId] ?? null;
}

const SWATCHES: Record<string, string> = {
  "colours.black-and-dark": "#1f1f1f",
  "colours.neutral": "linear-gradient(90deg,#f1ebe0 0 33%,#c9bfae 33% 66%,#8f8a82 66%)",
  "colours.earthy": "linear-gradient(90deg,#a0693f 0 33%,#6f7a46 33% 66%,#c2853d 66%)",
  "colours.pastel": "linear-gradient(90deg,#f7c6d0 0 33%,#c6e2f7 33% 66%,#d3f0c8 66%)",
  "colours.vibrant": "linear-gradient(90deg,#e8203c 0 33%,#ffc400 33% 66%,#0a8fdc 66%)",
  "colours.jewel": "linear-gradient(90deg,#0e6b4f 0 33%,#5b1d73 33% 66%,#143a8c 66%)",
};

/** The CSS `background` for a `colours.*` option, or null for any other id. */
export const colourSwatch = (optionId: string): string | null => SWATCHES[optionId] ?? null;
