/** What the dashboard sidebar shows about the profile: the incomplete signal and its words. */
import { STEPS } from "./onboarding";
import { profileDone } from "./profile-progress";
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
 * The items to flag on My Profile, from what the profile holds: gender, sizes, colour and location
 * once the API's `signal` is true, plus a style or fragrance quiz not taken yet once the user has
 * onboarded or skipped onboarding (a user still to be onboarded gets no flag). Null means no signal.
 */
export function incompleteFor(view: ProfileView | null): Gap[] | null {
  if (!view) return null;
  const done = profileDone(view);
  const gaps: Gap[] = [];
  if (view.onboarding.signal) {
    if (!done.gender) gaps.push("gender");
    if (!done.sizes) gaps.push("sizes");
    if (!done.colour) gaps.push("colour");
    if (!done.location) gaps.push("shopping");
  }
  if (view.onboarding.onboarded) {
    if (!done.style) gaps.push("style");
    if (!done.fragrance) gaps.push("fragrance");
  }
  const missing = inOrder(gaps);
  return missing.length > 0 ? missing : null;
}
