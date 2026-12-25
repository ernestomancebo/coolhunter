/** The landing page's taste test: three picks, kept in the browser only, never sent anywhere. */
export const TASTE_PALETTES = [
  { label: "Warm autumn", swatches: ["#5b6b3a", "#b5603c", "#d9a441"] },
  { label: "Cool summer", swatches: ["#8aa4c8", "#b9a5c9", "#c9d6e2"] },
  { label: "Deep winter", swatches: ["#1f2a44", "#7a1f3d", "#e6e6e6"] },
  { label: "Light spring", swatches: ["#f2b8a0", "#9fcf9a", "#f4e2a8"] },
] as const;

export const TASTE_SIZES = ["XS", "S", "M", "L", "XL"] as const;
export const TASTE_SCENTS = ["Woody", "Fresh", "Floral", "Spicy"] as const;

export type TastePicks = { palette: number | null; size: number | null; scent: number | null };

export const NO_PICKS: TastePicks = { palette: null, size: null, scent: null };
export const TASTE_TOTAL = 3;

export function pickedCount(picks: TastePicks): number {
  return [picks.palette, picks.size, picks.scent].filter((pick) => pick !== null).length;
}

/** The preview heading: it says "picked", so it is never mistaken for the profile's own six parts. */
export function tasteHeading(picks: TastePicks): string {
  return `Your profile · ${pickedCount(picks)} of ${TASTE_TOTAL} picked`;
}

export function tasteRows(picks: TastePicks): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = [];
  const palette = picks.palette === null ? undefined : TASTE_PALETTES[picks.palette];
  const size = picks.size === null ? undefined : TASTE_SIZES[picks.size];
  const scent = picks.scent === null ? undefined : TASTE_SCENTS[picks.scent];
  if (palette) rows.push({ label: "Colour palette", value: palette.label });
  if (size) rows.push({ label: "Size", value: size });
  if (scent) rows.push({ label: "Scent family", value: scent });
  return rows;
}

export function tasteHint(picks: TastePicks): string {
  const count = pickedCount(picks);
  if (count === 0) return "Tap a palette, a size or a scent to start.";
  if (count < TASTE_TOTAL) return "Good start. One or two more taps.";
  return "Join to add gender, style, a selfie colour study and your country.";
}
