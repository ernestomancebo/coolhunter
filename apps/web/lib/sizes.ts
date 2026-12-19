/**
 * The size pickers' state (four class cards) and how it maps to the profile's
 * sizes. The API stores `{garment_class, notation, value}` and reads the
 * notation back from the value with `classify_size` (domain/profile.py), so the
 * values written here keep to its shapes: letters ("M", "3XL"), waist x length
 * ("30x30"), and anything else as a number ("18", "EU 43").
 */
import type { SizeView } from "@/lib/profile";

export type UiClass = "outer" | "top" | "bottom" | "feet";
export type FootwearScale = "EU" | "US" | "UK";
export type UiSize = {
  letter?: string;
  number?: string;
  waist?: string;
  length?: string;
  scale?: FootwearScale;
  size?: string;
};
export type UiSizes = Partial<Record<UiClass, UiSize>>;
export type SizePatch = SizeView;

export const UI_CLASSES: readonly UiClass[] = ["outer", "top", "bottom", "feet"];

const BOTTOMS = ["pants", "shorts", "skirt"] as const;
/** Every garment class the pickers own; a save replaces all of them. */
const OWNED = ["outer", "top", ...BOTTOMS, "footwear"] as const;
const SCALES: readonly FootwearScale[] = ["EU", "US", "UK"];

const FOOTWEAR = /^(EU|US|UK)\s+(\d+(?:\.\d+)?)$/i;
const WAIST_LENGTH = /^(\d{2,3})\s*[x/]\s*(\d{2,3})$/i;

const filled = (value: string | undefined): value is string => value !== undefined && value.trim() !== "";

/**
 * The PATCH body for the pickers' state. It clears every class the pickers own
 * and then writes what is picked, so a value taken away is gone. Bottom letter
 * and number go on pants, shorts and skirt; waist x length on pants only.
 */
export function toPatch(ui: UiSizes): { sizes: SizePatch[]; clear_sizes: string[] } {
  const sizes: SizePatch[] = [];
  const put = (garment_class: string, notation: SizePatch["notation"], value: string | undefined) => {
    if (filled(value)) sizes.push({ garment_class, notation, value: value.trim() });
  };
  for (const cls of ["outer", "top"] as const) {
    put(cls, "letter", ui[cls]?.letter);
    put(cls, "number", ui[cls]?.number);
  }
  const bottom = ui.bottom ?? {};
  for (const notation of ["letter", "number"] as const) {
    for (const garment_class of BOTTOMS) put(garment_class, notation, bottom[notation]);
  }
  if (filled(bottom.waist) && filled(bottom.length)) {
    put("pants", "waist_length", `${bottom.waist.trim()}x${bottom.length.trim()}`);
  }
  const feet = ui.feet ?? {};
  if (feet.scale && filled(feet.size)) put("footwear", "number", `${feet.scale} ${feet.size.trim()}`);
  return { sizes, clear_sizes: [...OWNED] };
}

function pick(sizes: readonly SizeView[], classes: readonly string[], notation: SizeView["notation"]) {
  for (const garment_class of classes) {
    const found = sizes.find((s) => s.garment_class === garment_class && s.notation === notation);
    if (found) return found.value;
  }
  return undefined;
}

function compact(size: UiSize): UiSize | undefined {
  const entries = Object.entries(size).filter(([, v]) => v !== undefined);
  return entries.length ? (Object.fromEntries(entries) as UiSize) : undefined;
}

/** The pickers' state from the profile's sizes; Bottom reads pants, then shorts, then skirt. */
export function fromProfile(sizes: readonly SizeView[]): UiSizes {
  const ui: UiSizes = {};
  for (const cls of ["outer", "top"] as const) {
    ui[cls] = compact({ letter: pick(sizes, [cls], "letter"), number: pick(sizes, [cls], "number") });
  }
  const waistLength = WAIST_LENGTH.exec(pick(sizes, ["pants"], "waist_length")?.trim() ?? "");
  ui.bottom = compact({
    letter: pick(sizes, BOTTOMS, "letter"),
    number: pick(sizes, BOTTOMS, "number"),
    waist: waistLength?.[1],
    length: waistLength?.[2],
  });
  const feet = FOOTWEAR.exec(pick(sizes, ["footwear"], "number")?.trim() ?? "");
  const scale = SCALES.find((s) => s === feet?.[1]?.toUpperCase());
  if (scale && feet?.[2]) ui.feet = { scale, size: feet[2] };
  return Object.fromEntries(Object.entries(ui).filter(([, v]) => v !== undefined)) as UiSizes;
}

/** The line under a class card: "M, 18", "M, 30x30", "EU 43"; "" when nothing is picked. */
export function summary(cls: UiClass, ui: UiSizes): string {
  const size = ui[cls] ?? {};
  const parts: (string | undefined)[] = [];
  if (cls === "feet") {
    parts.push(size.scale && filled(size.size) ? `${size.scale} ${size.size.trim()}` : undefined);
  } else {
    parts.push(size.letter, size.number);
    if (cls === "bottom" && filled(size.waist) && filled(size.length)) {
      parts.push(`${size.waist.trim()}x${size.length.trim()}`);
    }
  }
  return parts.filter(filled).map((p) => p.trim()).join(", ");
}
