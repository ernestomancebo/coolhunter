import type { ProfileView } from "./profile";
import { profileDone } from "./profile-progress";

type Rule = { when(view: ProfileView): boolean; text: string };

/** In priority order; the first three that apply are offered. */
const RULES: Rule[] = [
  { when: (v) => profileDone(v).colour, text: "Which colours suit me best?" },
  { when: (v) => profileDone(v).fragrance, text: "Suggest a perfume like my favourites." },
  { when: (v) => profileDone(v).sizes, text: "Show me a jacket in my size." },
  { when: (v) => profileDone(v).style, text: "Find me something that fits my style." },
  { when: () => true, text: "Help me find a perfume I'd love." },
  { when: () => true, text: "What can you help me with?" },
];

/** Up to three starter prompts for the empty chat, chosen from what the profile knows. */
export function starterPrompts(view: ProfileView): string[] {
  return RULES.filter((rule) => rule.when(view))
    .map((rule) => rule.text)
    .slice(0, 3);
}
