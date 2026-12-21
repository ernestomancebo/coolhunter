/** The one-line summaries on My Profile's rows; null means the row is empty ("None"). */
import { COUNTRIES, type Country } from "./countries";
import type { FragranceView } from "./fragrance-quiz";
import type {
  ClothingCategory,
  ClothingPreferences,
  Gender,
  PersonalStyleView,
  ShoppingDepartment,
} from "./profile";
import { summary, UI_CLASSES, type UiClass, type UiSizes } from "./sizes";
import type { Archetype } from "./style-quiz";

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

const ARCHETYPE_NAMES: Record<Archetype, string> = {
  sporty: "Sporty",
  classic: "Classic",
  elegant: "Elegant",
  romantic: "Romantic",
  creative: "Creative",
  dramatic: "Dramatic",
  magnetic: "Magnetic",
};

export const archetypeLabel = (archetype: Archetype): string => ARCHETYPE_NAMES[archetype];

/** One line per archetype: appearance · silhouette · details. */
export const ARCHETYPE_BLURBS: Record<Archetype, string> = {
  sporty: "Relaxed · loose and comfortable · functional",
  classic: "Timeless · tailored · traditional patterns",
  elegant: "Sophisticated · refined and clean · understated finishes",
  romantic: "Soft · flowing · lace and florals",
  creative: "Original · unconventional · eclectic patterns",
  dramatic: "Striking · sculptural · studs and metallic hardware",
  magnetic: "Glamorous · fitted · sheer fabrics and satin",
};

/** The row's one-line summary: the primary styles, or null when there is no result. */
export function styleSummary(style: PersonalStyleView | null): string | null {
  if (!style || style.primary.length === 0) return null;
  return style.primary.map(archetypeLabel).join(" · ");
}

const OPTION_LABELS: Record<string, string> = {
  "colours.black-and-dark": "Black and dark",
  "materials.silk-satin": "Silk & satin",
  "materials.technical": "Technical fabrics",
  "aesthetics.punk-rock": "Punk and rock",
  "aesthetics.avant-garde": "Avant-garde",
  "colours.jewel": "Jewel tones",
};

/** "aesthetics.quiet-luxury" becomes "Quiet luxury". */
function optionLabel(id: string): string {
  const known = OPTION_LABELS[id];
  if (known) return known;
  const words = (id.split(".")[1] ?? id).replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function styleLabels(style: PersonalStyleView): {
  primary: { name: string; blurb: string }[];
  secondary: string[];
  liked: string[];
  avoided: string[];
} {
  return {
    primary: style.primary.map((a) => ({ name: archetypeLabel(a), blurb: ARCHETYPE_BLURBS[a] })),
    secondary: style.secondary.map(archetypeLabel),
    liked: style.liked.map(optionLabel),
    avoided: style.avoided.map(optionLabel),
  };
}

const SCENT_LABELS: Record<string, string> = {
  citrus: "Citrus",
  green: "Green & herbal",
  water: "Marine & mineral",
  floral: "Flowers",
  fruit: "Fruit",
  woods: "Woods",
  moss: "Earth & moss",
  sweet: "Sweet & warm",
  spice: "Spices",
  smoke: "Smoke & leather",
  musk: "Clean & powdery",
  everyday: "Everyday",
  work: "Work",
  evening: "Evening",
  date: "Date",
  special: "Special occasion",
  home: "At home",
};
export function fragranceLabels(fragrance: FragranceView) {
  const label = (ids: string[]) =>
    ids
      .filter((id) => id !== "unsure" && id !== "no-fragrance")
      .map((id) => SCENT_LABELS[id] ?? id);
  const { answers, title } = fragrance.preferences;
  return {
    title,
    notes: label(answers.notes),
    occasions: label(answers.occasions),
    avoids: label(answers.avoids),
    favourites: answers.favourites,
  };
}

export const DEPARTMENT_LABELS: Record<ShoppingDepartment, string> = {
  mens: "Menswear",
  womens: "Womenswear",
  any: "Any department",
  unisex: "Unisex",
};

export const CATEGORY_LABELS: Record<ClothingCategory, string> = {
  colour: "Colour",
  material: "Material",
  silhouette: "Silhouette",
  aesthetic: "Aesthetic",
  brand: "Brand",
};

/** Stored quiz slugs whose label is not just the slug spelled out. */
const SILHOUETTE_LABELS: Record<string, string> = {
  sporty: "Loose and comfortable",
  classic: "Tailored",
  elegant: "Refined and clean",
  romantic: "Flowing",
  creative: "Unconventional",
  dramatic: "Sculptural",
  magnetic: "Fitted",
};
const QUESTION_OF: Partial<Record<ClothingCategory, string>> = {
  colour: "colours",
  material: "materials",
  aesthetic: "aesthetics",
};
const SLUG_LABELS: Record<string, string> = { "aesthetics.quiet-luxury": "Quiet luxury" };

/**
 * A friendly label for a stored value: the style quiz's label for its slug, else the value itself
 * (free text the shopper typed or said), with the first letter capitalised. Brands keep their case.
 */
export function clothingValueLabel(category: ClothingCategory, value: string): string {
  if (category === "silhouette" && SILHOUETTE_LABELS[value]) return SILHOUETTE_LABELS[value];
  const question = QUESTION_OF[category];
  if (question) {
    const id = `${question}.${value}`;
    const known = OPTION_LABELS[id] ?? SLUG_LABELS[id];
    if (known) return known;
  }
  return category === "brand" ? value : value.charAt(0).toUpperCase() + value.slice(1);
}

export type ClothingTag = { category: ClothingCategory; value: string; label: string };

/** The choices grouped for display: liked, avoided and never shown, in the order they were stated. */
export function clothingGroups(preferences: ClothingPreferences): {
  liked: ClothingTag[];
  avoided: ClothingTag[];
  excluded: ClothingTag[];
} {
  const tag = (c: ClothingPreferences["choices"][number]): ClothingTag => ({
    category: c.category,
    value: c.value,
    label: clothingValueLabel(c.category, c.value),
  });
  const of = (polarity: string) =>
    preferences.choices.filter((c) => c.polarity === polarity).map(tag);
  return { liked: of("like"), avoided: of("avoid"), excluded: of("exclude") };
}

/** The row's one-line summary, or null when nothing was stated. */
export function clothingSummary(preferences: ClothingPreferences): string | null {
  const parts = [
    preferences.department ? DEPARTMENT_LABELS[preferences.department] : null,
    preferences.choices.length > 0
      ? `${preferences.choices.length} ${preferences.choices.length === 1 ? "preference" : "preferences"}`
      : null,
  ].filter((p) => p !== null);
  return parts.length > 0 ? parts.join(" · ") : null;
}
