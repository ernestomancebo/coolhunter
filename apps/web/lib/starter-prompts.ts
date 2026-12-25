import type { ProfileView } from "./profile";
import { type ProfileProgress, profileDone, progressFor } from "./profile-progress";

type Rule = { when(view: ProfileView): boolean; text: string };

const ALWAYS_PROMPTS = ["Help me find a perfume I'd love.", "What can you help me with?"];

/** In priority order; the first three that apply are offered. */
const RULES: Rule[] = [
  { when: (v) => profileDone(v).colour, text: "Which colours suit me best?" },
  { when: (v) => profileDone(v).fragrance, text: "Suggest a perfume like my favourites." },
  { when: (v) => profileDone(v).sizes, text: "Show me a jacket in my size." },
  { when: (v) => profileDone(v).style, text: "Find me something that fits my style." },
  ...ALWAYS_PROMPTS.map((text): Rule => ({ when: () => true, text })),
];

/** Up to three starter prompts for the empty chat, chosen from what the profile knows. */
export function starterPrompts(view: ProfileView): string[] {
  return RULES.filter((rule) => rule.when(view))
    .map((rule) => rule.text)
    .slice(0, 3);
}

/** What the empty chat needs from the profile; a failed read keeps only the always-prompts. */
export function chatEmptyProps(view: ProfileView | null): {
  progress: ProfileProgress | null;
  prompts: string[];
} {
  if (!view) return { progress: null, prompts: [...ALWAYS_PROMPTS] };
  return { progress: progressFor(view), prompts: starterPrompts(view) };
}
