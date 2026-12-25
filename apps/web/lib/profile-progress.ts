import type { ProfileView } from "./profile";
import { genderLabel, locationSummary, sizesSummary } from "./profile-summary";
import { fromProfile } from "./sizes";

/** What My Profile still lacks, for the progress strip. Each part is done or not; nothing is scored. */
export const PROFILE_PARTS = [
  { key: "gender", label: "Gender", anchor: "profile-gender" },
  { key: "sizes", label: "Sizes", anchor: "profile-sizes" },
  { key: "colour", label: "Colour palette", anchor: "profile-colour" },
  { key: "style", label: "My Style", anchor: "profile-style" },
  { key: "fragrance", label: "My Fragrance", anchor: "profile-fragrance" },
  { key: "location", label: "Country and currency", anchor: "profile-location" },
] as const;

export type ProfilePartKey = (typeof PROFILE_PARTS)[number]["key"];

export type ProfileProgress = {
  done: number;
  total: number;
  complete: boolean;
  parts: { key: ProfilePartKey; label: string; anchor: string; done: boolean }[];
};

export function profileProgress(done: Record<ProfilePartKey, boolean>): ProfileProgress {
  const parts = PROFILE_PARTS.map((part) => ({ ...part, done: done[part.key] }));
  const count = parts.filter((part) => part.done).length;
  return { done: count, total: parts.length, complete: count === parts.length, parts };
}

/** Which parts of the profile are filled in, from the facts themselves. */
export function profileDone(view: ProfileView): Record<ProfilePartKey, boolean> {
  return {
    gender: genderLabel(view.gender) !== null,
    sizes: sizesSummary(fromProfile(view.sizes)) !== null,
    colour: view.colour !== null,
    style: view.personal_style !== null,
    fragrance: view.fragrance !== null,
    location: locationSummary(view.country, view.currency) !== null,
  };
}

export const progressFor = (view: ProfileView): ProfileProgress =>
  profileProgress(profileDone(view));

/** Where to go to fill in a part: the quizzes have their own pages, the rest are rows on My Profile. */
export function partHref(key: ProfilePartKey): string {
  if (key === "style") return "/profile/style-quiz";
  if (key === "fragrance") return "/profile/fragrance-quiz";
  const part = PROFILE_PARTS.find((p) => p.key === key);
  return `/profile#${part?.anchor}`;
}

/** The first part still to do, or null when the profile is complete. */
export function nextMove(progress: ProfileProgress): ProfileProgress["parts"][number] | null {
  return progress.parts.find((part) => !part.done) ?? null;
}
