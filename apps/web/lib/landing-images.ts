/**
 * The landing page's background photos: licensed stock (Unsplash or Pexels
 * licence: commercial use allowed), credited on /privacy. Files live in
 * public/landing/. `position` is the CSS object-position that keeps the
 * person in frame on narrow screens.
 */
export type LandingImage = {
  src: string;
  photographer: string;
  source: string;
  licence: "Unsplash License" | "Pexels License";
  position: string;
};

export const LANDING_IMAGES: readonly LandingImage[] = [];

/** Shown while there are no photos: soft gradients in the page's palette. */
export const PLACEHOLDER_GRADIENTS: readonly string[] = [
  "linear-gradient(135deg, #3b2f2f 0%, #8c6e5d 50%, #d9c3a5 100%)",
  "linear-gradient(135deg, #1f2a36 0%, #4b5d6b 50%, #b8a99a 100%)",
  "linear-gradient(135deg, #2e2a24 0%, #6b5b4b 50%, #c9b79c 100%)",
];
