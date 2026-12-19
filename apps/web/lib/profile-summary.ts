/** The one-line summaries on My Profile's rows; null means the row is empty ("None"). */
import { COUNTRIES, type Country } from "./countries";
import type { Gender } from "./profile";
import { summary, UI_CLASSES, type UiClass, type UiSizes } from "./sizes";

const GENDER_LABELS: Record<Gender, string> = {
  female: "Female",
  male: "Male",
  "non-binary": "Non-binary",
};
const CLASS_LABELS: Record<UiClass, string> = {
  outer: "Outerwear",
  top: "Top",
  bottom: "Bottom",
  feet: "Feet",
};

export const genderLabel = (gender: Gender | null): string | null =>
  gender ? GENDER_LABELS[gender] : null;

/** "Top M, 18 · Bottom M, 30x30" for the classes that hold a size. */
export function sizesSummary(ui: UiSizes): string | null {
  const parts = UI_CLASSES.flatMap((cls) => {
    const text = summary(cls, ui);
    return text ? [`${CLASS_LABELS[cls]} ${text}`] : [];
  });
  return parts.length > 0 ? parts.join(" · ") : null;
}

export function locationSummary(
  country: string | null,
  currency: string | null,
): { country: Country | null; currency: string | null } | null {
  if (!country && !currency) return null;
  const known = country ? COUNTRIES.find((c) => c.code === country.toUpperCase()) : undefined;
  return {
    country: known ?? (country ? { code: country, name: country } : null),
    currency: currency || null,
  };
}
