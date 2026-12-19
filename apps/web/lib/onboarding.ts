/** Pure rules of the onboarding: step order, when a step is done, when a pick moves on, who is sent to it. */
import type { OnboardingStep, ProfileView } from "./profile";
import { fromProfile, summary, UI_CLASSES } from "./sizes";

export const STEPS: readonly OnboardingStep[] = ["gender", "sizes", "colour", "shopping"];

export type Facts = Pick<ProfileView, "gender" | "sizes" | "colour" | "country" | "currency">;

/** The neighbouring step, or null past either end. */
export function nextStep(step: OnboardingStep, direction: 1 | -1): OnboardingStep | null {
  return STEPS[STEPS.indexOf(step) + direction] ?? null;
}

/**
 * The step the flow opens on: the first whose facts are missing, else the first. The API's `incomplete`
 * counts shopping done with a country alone, but the step needs the currency too.
 */
export function firstStep(view: ProfileView): OnboardingStep {
  const missing = new Set(view.onboarding.incomplete);
  if (!view.currency) missing.add("shopping");
  return STEPS.find((step) => missing.has(step)) ?? "gender";
}

/** True when the step's required data is in. */
export function isComplete(step: OnboardingStep, facts: Facts): boolean {
  switch (step) {
    case "gender":
      return facts.gender !== null;
    case "sizes": {
      const ui = fromProfile(facts.sizes);
      return UI_CLASSES.every((cls) => summary(cls, ui) !== "");
    }
    case "colour":
      return facts.colour !== null;
    case "shopping":
      return Boolean(facts.country) && Boolean(facts.currency);
  }
}

/**
 * True only when this visit moved the step from incomplete to complete. A step that was already
 * complete before the pick (resume, Back) never advances by itself.
 */
export function autoAdvance(step: OnboardingStep, before: Facts, after: Facts): boolean {
  return !isComplete(step, before) && isComplete(step, after);
}

/** Whether /onboarding keeps the user: only someone with no record, so a reload mid-flow resumes. */
export function mayStayOnOnboarding(view: ProfileView | null): boolean {
  return view !== null && view.onboarding.onboarded === null;
}

/**
 * Whether /chat sends the user to the onboarding, by the API's `needed`. A missing profile never does:
 * the chat opens. Known limitation: a user who left mid-flow after saving facts has `needed` false and
 * no record, and cannot be told from an existing user with facts, so /chat does not send them back.
 */
export function shouldOnboard(view: ProfileView | null): boolean {
  return view !== null && view.onboarding.needed && view.onboarding.onboarded === null;
}
