import { describe, expect, it } from "vitest";
import { NEXT, PROFILE_PART_LABELS, TODAY } from "@/lib/landing-copy";
import { DEMO_SCENES } from "@/lib/landing-demo";
import {
  NO_PICKS,
  pickedCount,
  TASTE_PALETTES,
  tasteHeading,
  tasteHint,
  tasteRows,
} from "@/lib/taste-test";

/** The 12 seasons the colour study can return. */
const SEASONS = [
  "Light spring",
  "Warm spring",
  "Bright spring",
  "Light summer",
  "Cool summer",
  "Soft summer",
  "Soft autumn",
  "Warm autumn",
  "Deep autumn",
  "Bright winter",
  "Cool winter",
  "Deep winter",
];

/** Words that would promise something the app does not do. */
const FORBIDDEN = /€|\$|£|price|stock|budget|avoid|score|free|coming soon|outfit photo|photo of/i;

describe("landing demo", () => {
  it("has the three example conversations", () => {
    expect(DEMO_SCENES.map((scene) => scene.id)).toEqual(["tops", "colours", "perfume"]);
  });

  it("only shows reasons the app produces: at most three per card, never a price or a promise", () => {
    for (const scene of DEMO_SCENES) {
      expect(scene.cards.length + (scene.swatches?.length ?? 0)).toBeGreaterThan(0);
      for (const group of scene.swatches ?? []) {
        for (const colour of group.colours) expect(colour.name).not.toMatch(FORBIDDEN);
      }
      expect(scene.cards.length).toBeLessThanOrEqual(6);
      for (const text of [scene.chip, scene.ask, scene.reply]) expect(text).not.toMatch(FORBIDDEN);
      for (const card of scene.cards) {
        expect(card.art).toBeTruthy();
        expect(card.why.length).toBeGreaterThanOrEqual(1);
        expect(card.why.length).toBeLessThanOrEqual(3);
        for (const text of [card.name, card.sub, ...card.why]) expect(text).not.toMatch(FORBIDDEN);
      }
    }
  });

  it("says the count in the reply, as the real phrasebook does", () => {
    for (const scene of DEMO_SCENES.filter((s) => s.id !== "colours")) {
      expect(scene.reply).toContain(String(scene.cards.length));
    }
  });
});

describe("landing copy", () => {
  it("lists what works today without anything greyed out or promised", () => {
    for (const line of [...TODAY, ...NEXT]) expect(line).not.toMatch(FORBIDDEN);
  });

  it("keeps the shopping advisor, closet and outfit builder under Next, not Today", () => {
    expect(NEXT).toEqual(["Closet cleanup", "Outfit builder", "Shopping advisor"]);
    expect(TODAY.join(" ")).not.toMatch(/closet|outfit builder|advisor/i);
  });

  it("names the six profile parts in the app's order", () => {
    expect(PROFILE_PART_LABELS).toHaveLength(6);
    expect(PROFILE_PART_LABELS[2]).toBe("Colour palette");
  });
});

describe("taste test", () => {
  it("offers only real seasons", () => {
    for (const palette of TASTE_PALETTES) expect(SEASONS).toContain(palette.label);
  });

  it("counts picks out of three and says picked", () => {
    expect(pickedCount(NO_PICKS)).toBe(0);
    expect(tasteHeading(NO_PICKS)).toBe("Your profile · 0 of 3 picked");
    const two = { palette: 0, size: 2, scent: null };
    expect(pickedCount(two)).toBe(2);
    expect(tasteHeading(two)).toBe("Your profile · 2 of 3 picked");
  });

  it("lists the picks in order and promises nothing is saved only through its hint", () => {
    expect(tasteRows({ palette: 0, size: 2, scent: 3 })).toEqual([
      { label: "Colour palette", value: "Warm autumn" },
      { label: "Size", value: "M" },
      { label: "Scent family", value: "Spicy" },
    ]);
    expect(tasteRows(NO_PICKS)).toEqual([]);
    expect(tasteHint({ palette: 0, size: 2, scent: 3 })).toMatch(/Join/);
  });
});
