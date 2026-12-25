/** What the product does today and what is next, for the landing page. Every line is true in production. */
export const TODAY = [
  "A profile that remembers your sizes, colours, style and scents",
  "A colour study from one selfie with a sheet of white paper",
  "Search for clothes in your own words, from shops that deliver to you",
  "Perfume suggestions based on the scents you like",
] as const;

/** Not live yet: a plain list, never greyed-out cards. */
export const NEXT = ["Closet cleanup", "Outfit builder", "Shopping advisor"] as const;

/** The six parts of My Profile, in the app's order. */
export const PROFILE_PART_LABELS = [
  "Gender",
  "Sizes",
  "Colour palette",
  "Style",
  "Fragrance",
  "Country and currency",
] as const;
