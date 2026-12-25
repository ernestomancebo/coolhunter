/** What the dashboard sidebar shows about the profile: the incomplete signal and its words. */
import { STEPS } from "./onboarding";
import type { OnboardingStep, ProfileView } from "./profile";

/** What the sidebar can flag: the API's onboarding steps, plus the two quizzes the API does not track. */
export type Gap = OnboardingStep | "style" | "fragrance";

const WORDS: Record<Gap, string> = {
  gender: "gender",
  sizes: "sizes",
  colour: "colour palette",
  shopping: "country",
  style: "style quiz",
  fragrance: "fragrance quiz",
};

const ORDER: readonly Gap[] = [...STEPS, "style", "fragrance"];
const inOrder = (gaps: readonly Gap[]) => ORDER.filter((g) => gaps.includes(g));

/** The missing items in words, ordered gender, sizes, colour palette, country, style quiz, fragrance quiz. */
export function missingLabel(missing: readonly Gap[]): string {
  return inOrder(missing)
    .map((g) => WORDS[g])
    .join(", ");
}

/**
 * The items to flag on My Profile: the API's `incomplete` when its `signal` is true, plus a style or
 * fragrance quiz not taken yet once the user has onboarded or skipped onboarding (a user still to be
 * onboarded gets no flag). Null means no signal.
 */
export function incompleteFor(view: ProfileView | null): Gap[] | null {
  if (!view) return null;
  const steps: Gap[] = view.onboarding.signal ? [...view.onboarding.incomplete] : [];
  const quizzes: Gap[] = [];
  if (view.onboarding.onboarded) {
    if (view.personal_style === null) quizzes.push("style");
    if (view.fragrance === null) quizzes.push("fragrance");
  }
  const missing = inOrder([...steps, ...quizzes]);
  return missing.length > 0 ? missing : null;
}
