import type { ProfileView } from "@/lib/profile";

/** A new user's profile as the API returns it: nothing set, onboarding needed. */
export const profile = (over: Partial<ProfileView> = {}): ProfileView => ({
  gender: null,
  sizes: [],
  colour: null,
  country: null,
  currency: null,
  joined_at: null,
  personal_style: null,
  fragrance: null,
  clothing_preferences: { department: null, department_confirmed_at: null, choices: [] },
  onboarding: {
    needed: true,
    onboarded: null,
    incomplete: ["gender", "sizes", "colour", "shopping"],
    signal: false,
  },
  ...over,
});
