/** Pure helpers for the size pickers: updating one class's slots and grouping a mixed number range. */
import type { Gender } from "@/lib/profile";
import type { UiClass, UiSize, UiSizes } from "@/lib/sizes";

/**
 * `value` with `patch` applied to one class. A key set to `undefined` clears that slot; a class left
 * with no slot is dropped. Changing the shoe scale drops the shoe size (it belongs to the old scale),
 * and clearing the scale clears Feet.
 */
export function setSlot(value: UiSizes, cls: UiClass, patch: Partial<UiSize>): UiSizes {
  const next: UiSize = { ...value[cls], ...patch };
  if (cls === "feet" && "scale" in patch && patch.scale !== value.feet?.scale) delete next.size;
  if (cls === "feet" && !next.scale) return withClass(value, cls, undefined);
  const entries = Object.entries(next).filter(([, v]) => v !== undefined);
  return withClass(value, cls, entries.length ? (Object.fromEntries(entries) as UiSize) : undefined);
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
export function numberGroups(gender: Gender | null, cls: UiClass, numbers: string[]): NumberGroup[] {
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
