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
/** The garment classes the pickers write, in the order clear_sizes lists them. */
const OWNED = ["outer", "top", ...BOTTOMS, "footwear"] as const;
const SCALES: readonly FootwearScale[] = ["EU", "US", "UK"];

const FOOTWEAR = /^(EU|US|UK)\s+(\d+(?:\.\d+)?)$/i;
const WAIST_LENGTH = /^(\d{2,3})\s*[x/]\s*(\d{2,3})$/i;

const filled = (value: string | undefined): value is string =>
  value !== undefined && value.trim() !== "";
const clean = (value: string | undefined) => (filled(value) ? value.trim() : undefined);

/** One stored (class, notation) a picker writes, and the value the pickers give it. */
type Slot = {
  garment_class: string;
  notation: SizeView["notation"];
  value: (ui: UiSizes) => string | undefined;
};

const waistLength = (ui: UiSizes) => {
  const waist = clean(ui.bottom?.waist);
  const length = clean(ui.bottom?.length);
  return waist && length ? `${waist}x${length}` : undefined;
};
const footwear = (ui: UiSizes) => {
  const size = clean(ui.feet?.size);
  return ui.feet?.scale && size ? `${ui.feet.scale} ${size}` : undefined;
};

const SLOTS: Record<UiClass, readonly Slot[]> = {
  outer: [
    { garment_class: "outer", notation: "letter", value: (ui) => clean(ui.outer?.letter) },
    { garment_class: "outer", notation: "number", value: (ui) => clean(ui.outer?.number) },
  ],
  top: [
    { garment_class: "top", notation: "letter", value: (ui) => clean(ui.top?.letter) },
    { garment_class: "top", notation: "number", value: (ui) => clean(ui.top?.number) },
  ],
  bottom: [
    ...(["letter", "number"] as const).flatMap((notation) =>
      BOTTOMS.map((garment_class) => ({
        garment_class,
        notation,
        value: (ui: UiSizes) => clean(ui.bottom?.[notation]),
      })),
    ),
    { garment_class: "pants", notation: "waist_length", value: waistLength },
  ],
  feet: [{ garment_class: "footwear", notation: "number", value: footwear }],
};

/**
 * The PATCH body that saves the pickers' state over the stored sizes `current`.
 * It writes only what the user changed and keeps what the pickers cannot show.
 *
 * A picker class (Outerwear, Top, Bottom, Feet) whose values equal what
 * `fromProfile(current)` shows is left alone: nothing is sent for it. A changed
 * one has its garment classes cleared (the API clears before it sets, and a
 * clear drops every notation of a class) and re-sent whole: for each slot the
 * user changed, the new value (none if cleared); for each slot left as it was,
 * the stored value as written ("32/32" stays "32/32", a shorts L under a pants
 * M stays L); and every stored value no slot holds, as stored.
 *
 * Bottom shows one letter and one number, read from pants, then shorts, then
 * skirt. Changing that letter or number writes it to all three; waist x length
 * lives on pants only. Feet is footwear "EU 43", "US 9.5", "UK 8".
 */
export function toPatch(
  ui: UiSizes,
  current: readonly SizeView[],
): { sizes: SizePatch[]; clear_sizes: string[] } {
  const baseline = fromProfile(current);
  const sizes: SizePatch[] = [];
  const cleared = new Set<string>();
  for (const cls of UI_CLASSES) {
    const slots = SLOTS[cls];
    const changed = slots.filter((slot) => slot.value(ui) !== slot.value(baseline));
    if (changed.length === 0) continue;
    const classes = new Set(slots.map((slot) => slot.garment_class));
    classes.forEach((c) => cleared.add(c));
    const stored = (slot: Slot) =>
      current.filter((s) => s.garment_class === slot.garment_class && s.notation === slot.notation);
    for (const slot of slots) {
      const value = slot.value(ui);
      if (!changed.includes(slot)) sizes.push(...stored(slot));
      else if (value)
        sizes.push({ garment_class: slot.garment_class, notation: slot.notation, value });
    }
    const held = (s: SizeView) =>
      slots.some((slot) => slot.garment_class === s.garment_class && slot.notation === s.notation);
    sizes.push(...current.filter((s) => classes.has(s.garment_class) && !held(s)));
  }
  return {
    sizes: sizes.map(({ garment_class, notation, value }) => ({ garment_class, notation, value })),
    clear_sizes: OWNED.filter((c) => cleared.has(c)),
  };
}

function pick(
  sizes: readonly SizeView[],
  classes: readonly string[],
  notation: SizeView["notation"],
) {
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
    ui[cls] = compact({
      letter: pick(sizes, [cls], "letter"),
      number: pick(sizes, [cls], "number"),
    });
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
  return parts
    .filter(filled)
    .map((p) => p.trim())
    .join(", ");
}
