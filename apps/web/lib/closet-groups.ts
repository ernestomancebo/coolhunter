import type { GarmentView, Verdict } from "./closet";
import { FAMILY_LABELS, typeLabel } from "./closet-types";

/** What the closet screens read off the garments. */

/** The garments the two questions are asked about; a refused photo has nothing to show. */
export const askable = (g: GarmentView) => g.reading === "queued" || g.reading === "ready";
export const answered = (g: GarmentView) => g.owner.still_wears !== null && g.owner.fit !== null;
export const unanswered = (g: GarmentView) => askable(g) && !answered(g);
export const refused = (g: GarmentView) => g.reading === "needs_retake" || g.reading === "failed";

/** How many wait to be checked, as the API counts them for the navigation's mark. */
export const toCheck = (garments: GarmentView[]) =>
  garments.filter((g) => !g.owner.checked && (g.reading === "ready" || refused(g))).length;

export const VERDICT_LABELS: Readonly<Record<Verdict, string>> = {
  go: "Go",
  upgrade: "Upgrade",
  combine: "Adjust or combine",
  stay: "Stay",
};
/** The order of the reveal. */
export const VERDICT_ORDER: readonly Verdict[] = ["go", "upgrade", "combine", "stay"];

const mainColour = (g: GarmentView) => [...g.look.colors].sort((a, b) => b.share - a.share)[0];

/** A garment as words: "Blazer, grey". */
export function garmentName(g: GarmentView): string {
  const { type, family } = g.kind;
  const kind = type ? typeLabel(type) : family ? FAMILY_LABELS[family] : "Garment";
  const colour = mainColour(g);
  return colour ? `${kind}, ${colour.name}` : kind;
}

/** A name for each garment that no other one has. */
export function garmentNames(garments: GarmentView[]): Map<string, string> {
  const seen = new Map<string, number>();
  return new Map(
    garments.map((g) => {
      const name = garmentName(g);
      const count = (seen.get(name) ?? 0) + 1;
      seen.set(name, count);
      return [g.id, count > 1 ? `${name} (${count})` : name];
    }),
  );
}
