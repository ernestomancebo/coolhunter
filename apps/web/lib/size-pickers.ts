/** Pure helpers for the size pickers: updating one class's slots and grouping a mixed number range. */
import type { Gender } from "@/lib/profile";
import type { UiClass, UiSize, UiSizes } from "@/lib/sizes";
import { footwearOptions, sizeOptions } from "@/lib/size-systems";

/** What clicking `value` does to a slot: a new value picks it, the value already picked clears it. */
export function pickedValue(selected: string | undefined, value: string): string | undefined {
  return selected === value ? undefined : value;
}

/** Only female and male users see their own table first; everyone else already has the union. */
export function canWiden(gender: Gender | null): boolean {
  return gender === "female" || gender === "male";
}

/** The gender whose table a picker shows: null (the union) once "Show all sizes" is on. */
export function pickerGender(gender: Gender | null, widened: boolean): Gender | null {
  return widened ? null : gender;
}

/** True when a stored value of this class is missing from the user's own table (so it would not show). */
export function outsideOwnTable(
  gender: Gender | null,
  cls: UiClass,
  size: UiSize | undefined,
): boolean {
  if (!size || !canWiden(gender)) return false;
  const missing = (list: string[], value: string | undefined) =>
    value !== undefined && !list.includes(value);
  if (cls === "feet")
    return size.scale !== undefined && missing(footwearOptions(gender, size.scale), size.size);
  const own = sizeOptions(gender, cls);
  return (
    missing(own.letters, size.letter) ||
    missing(own.numbers, size.number) ||
    missing(own.waists, size.waist) ||
    missing(own.lengths, size.length)
  );
}

/**
 * `value` with `patch` applied to one class. A key set to `undefined` clears that slot; a class left
 * with no slot is dropped. Changing the shoe scale drops the shoe size (it belongs to the old scale),
 * and clearing the scale clears Feet.
 */
export function setSlot(value: UiSizes, cls: UiClass, patch: Partial<UiSize>): UiSizes {
  const next: UiSize = { ...value[cls], ...patch };
  // A new scale drops the old size, which belonged to another scale; no old scale, nothing to drop.
  if (cls === "feet" && value.feet?.scale && "scale" in patch && patch.scale !== value.feet.scale)
    delete next.size;
  if (cls === "feet" && !next.scale) return withClass(value, cls, undefined);
  const entries = Object.entries(next).filter(([, v]) => v !== undefined);
  return withClass(
    value,
    cls,
    entries.length ? (Object.fromEntries(entries) as UiSize) : undefined,
  );
}

function withClass(value: UiSizes, cls: UiClass, size: UiSize | undefined): UiSizes {
  const next = { ...value };
  if (size) next[cls] = size;
  else delete next[cls];
  return next;
}

export type NumberGroup = { label: string | null; values: string[] };

/**
 * The number picker's groups. For one gender it is a single unlabelled group. Non-binary and unset
 * users get the union of both tables, which mixes the women's US scale (00 to 20) and the men's EU
 * scale (40 to 64) for tops, outerwear and bottoms, so those are shown apart and captioned.
 */
export function numberGroups(
  gender: Gender | null,
  cls: UiClass,
  numbers: string[],
): NumberGroup[] {
  const mixed = (gender === null || gender === "non-binary") && cls !== "feet";
  if (!mixed) return [{ label: null, values: numbers }];
  const women = numbers.filter((n) => Number(n) <= 20);
  const men = numbers.filter((n) => Number(n) >= 40);
  const other = numbers.filter((n) => Number(n) > 20 && Number(n) < 40);
  return [
    { label: "US women's", values: women },
    { label: "EU men's", values: men },
    { label: "Other", values: other },
  ].filter((g) => g.values.length > 0);
}
