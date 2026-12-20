/** Which picture a style quiz option gets when it has no photo: an icon name, or a colour swatch. */

/** The Tabler icon (without its `Icon` prefix) that carries each option's meaning on questions 1 to 4. */
const ICONS = {
  // How do you want to look? Each icon is the feeling itself.
  "appearance.sporty": "Armchair", // relaxed
  "appearance.classic": "Infinity", // timeless
  "appearance.elegant": "GlassChampagne", // sophisticated
  "appearance.romantic": "Feather", // soft
  "appearance.creative": "Sunglasses", // original
  "appearance.dramatic": "Bolt", // striking
  "appearance.magnetic": "Diamond", // glamorous
  // Which outfits do you love? A garment or accessory that says it.
  "outfit.sporty": "ShirtSport",
  "outfit.classic": "Tie",
  "outfit.elegant": "Jacket",
  "outfit.romantic": "Cloud",
  "outfit.creative": "NeedleThread",
  "outfit.dramatic": "Flame",
  "outfit.magnetic": "Diamond",
  // Which silhouettes suit you? The shape or the way it moves.
  "silhouette.sporty": "Wind",
  "silhouette.classic": "Ruler",
  "silhouette.elegant": "RectangleVertical",
  "silhouette.romantic": "WaveSine",
  "silhouette.creative": "Shape2",
  "silhouette.dramatic": "Cube",
  "silhouette.magnetic": "BodyScan",
  // Which details catch your eye? The detail itself.
  "details.sporty": "Tools",
  "details.classic": "GridPattern",
  "details.elegant": "Blur",
  "details.romantic": "Flower",
  "details.creative": "Confetti",
  "details.dramatic": "Zip",
  "details.magnetic": "Texture",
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
