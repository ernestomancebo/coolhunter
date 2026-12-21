/** The one-line summaries on My Profile's rows; null means the row is empty ("None"). */
import { COUNTRIES, type Country } from "./countries";
import type { FragranceView } from "./fragrance-quiz";
import type { Gender, PersonalStyleView } from "./profile";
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
const PROJECTION_LABELS: Record<string, string> = {
  close: "Close to skin",
  moderate: "Moderate",
  prominent: "Prominent",
};

/** The class label beside a stated note: only a class the quiz names, never invented. */
export const scentClassLabel = (scentClass: string | null): string | null =>
  scentClass ? (SCENT_LABELS[scentClass] ?? null) : null;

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
    projection: PROJECTION_LABELS[answers.projection] ?? null,
  };
}
