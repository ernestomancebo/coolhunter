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
