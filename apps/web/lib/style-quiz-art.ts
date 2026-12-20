/** Which picture a style quiz option gets when it has no photo: an icon name, or a colour swatch. */

export type QuizIcon =
  | "barbell"
  | "watch"
  | "diamond"
  | "flower-tulip"
  | "palette"
  | "lightning"
  | "magnet"
  | "sneaker"
  | "t-shirt"
  | "dress"
  | "flower"
  | "scissors"
  | "skull"
  | "handbag";

/** The seven archetypes in the order the quiz lists them. */
const BY_ARCHETYPE: Record<string, QuizIcon> = {
  sporty: "barbell",
  classic: "watch",
  elegant: "diamond",
  romantic: "flower-tulip",
  creative: "palette",
  dramatic: "lightning",
  magnetic: "magnet",
};

const OUTFIT: Record<string, QuizIcon> = {
  sporty: "sneaker",
  classic: "t-shirt",
  elegant: "dress",
  romantic: "flower",
  creative: "scissors",
  dramatic: "skull",
  magnetic: "handbag",
};

/** The icon for an `appearance.*`, `outfit.*`, `silhouette.*` or `details.*` option; null for any other id. */
export function quizIcon(optionId: string): QuizIcon | null {
  const [question, archetype] = optionId.split(".");
  if (!question || !archetype) return null;
  if (question === "outfit") return OUTFIT[archetype] ?? null;
  if (["appearance", "silhouette", "details"].includes(question)) {
    return BY_ARCHETYPE[archetype] ?? null;
  }
  return null;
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
