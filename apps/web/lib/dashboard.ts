/** What the dashboard sidebar shows about the profile: the incomplete signal and its words. */
import { STEPS } from "./onboarding";
import type { OnboardingStep, ProfileView } from "./profile";

const WORDS: Record<OnboardingStep, string> = {
  gender: "gender",
  sizes: "sizes",
  colour: "colour palette",
  shopping: "country",
};

const inOrder = (steps: readonly OnboardingStep[]) => STEPS.filter((s) => steps.includes(s));

/** The missing items in words, ordered gender, sizes, colour palette, country. */
export function missingLabel(missing: readonly OnboardingStep[]): string {
  return inOrder(missing)
    .map((s) => WORDS[s])
    .join(", ");
}

/**
 * The items to flag on My Profile: the API's `incomplete`, only when its `signal` is true (the user has
 * onboarded and something is missing). Never recomputed here; null means no dot.
 */
export function incompleteFor(view: ProfileView | null): OnboardingStep[] | null {
  if (!view?.onboarding.signal) return null;
  const missing = inOrder(view.onboarding.incomplete);
  return missing.length > 0 ? missing : null;
}
