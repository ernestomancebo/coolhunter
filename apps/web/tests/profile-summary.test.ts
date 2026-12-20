import { describe, expect, it } from "vitest";
import type { PersonalStyleView } from "@/lib/profile";
import {
  ARCHETYPE_BLURBS,
  archetypeLabel,
  genderLabel,
  locationSummary,
  sizesSummary,
  styleLabels,
  styleSummary,
} from "@/lib/profile-summary";
import { fromProfile } from "@/lib/sizes";
import manifest from "@/lib/style-quiz-manifest.json";

describe("profile summaries", () => {
  it("labels the gender, or None", () => {
    expect(genderLabel("non-binary")).toBe("Non-binary");
    expect(genderLabel(null)).toBeNull();
  });
  it("lists the classes that have sizes, or None", () => {
    expect(sizesSummary({})).toBeNull();
    const ui = fromProfile([
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "top", notation: "number", value: "18" },
    ]);
    expect(sizesSummary(ui)).toBe("Top M, 18");
  });
  it("names the country with its currency, or either alone, or None", () => {
    expect(locationSummary("ES", "EUR")).toEqual({
      country: { code: "ES", name: "Spain" },
      currency: "EUR",
    });
    expect(locationSummary(null, "EUR")).toEqual({ country: null, currency: "EUR" });
    expect(locationSummary(null, null)).toBeNull();
  });
});

const style = (over: Partial<PersonalStyleView>): PersonalStyleView => ({
  affinities: [],
  primary: ["classic"],
  secondary: [],
  liked: [],
  avoided: [],
  version: 1,
  confirmed_at: "2026-12-19T00:00:00Z",
  ...over,
});

describe("option labels", () => {
  const ids = Object.keys(manifest).filter((id) => /^(colours|materials|aesthetics)\./.test(id));
  const labelOf = (id: string) => styleLabels(style({ liked: [id] })).liked[0];
  it("covers the manifest and reads as a label for every option", () => {
    expect(ids.length).toBeGreaterThan(0);
    for (const id of ids) {
      const label = labelOf(id);
      expect(label, id).toMatch(/^\p{Lu}/u);
      // a hyphen is only right where the word has one
      if (id !== "aesthetics.avant-garde") expect(label, id).not.toMatch(/-/);
    }
  });
  it("uses the written-out labels where the slug reads wrong", () => {
    expect(labelOf("colours.black-and-dark")).toBe("Black and dark");
    expect(labelOf("materials.silk-satin")).toBe("Silk & satin");
    expect(labelOf("materials.technical")).toBe("Technical fabrics");
    expect(labelOf("aesthetics.punk-rock")).toBe("Punk and rock");
    expect(labelOf("aesthetics.avant-garde")).toBe("Avant-garde");
    expect(labelOf("colours.jewel")).toBe("Jewel tones");
  });
  it("never throws on an unknown id", () => {
    expect(labelOf("colours.unheard-of")).toBe("Unheard of");
    expect(labelOf("nonsense")).toBe("Nonsense");
  });
});

describe("style summaries", () => {
  it("joins the primary styles, or null", () => {
    expect(styleSummary(null)).toBeNull();
    expect(styleSummary(style({ primary: [] }))).toBeNull();
    expect(styleSummary(style({}))).toBe("Classic");
    expect(styleSummary(style({ primary: ["classic", "elegant"] }))).toBe("Classic · Elegant");
    expect(styleSummary(style({ primary: ["elegant", "classic"] }))).toBe("Elegant · Classic");
  });
  it("names an archetype and has a blurb for all seven", () => {
    expect(archetypeLabel("classic")).toBe("Classic");
    expect(Object.keys(ARCHETYPE_BLURBS)).toHaveLength(7);
    expect(ARCHETYPE_BLURBS.classic).toBe("Timeless · tailored · traditional patterns");
    expect(ARCHETYPE_BLURBS.elegant).toBe(
      "Sophisticated · refined and clean · understated finishes",
    );
  });
  it("turns a style into labels", () => {
    const labels = styleLabels(
      style({
        primary: ["classic", "elegant"],
        secondary: ["romantic"],
        liked: ["colours.pastel", "materials.silk-satin"],
        avoided: ["aesthetics.quiet-luxury"],
      }),
    );
    expect(labels.primary).toEqual([
      { name: "Classic", blurb: ARCHETYPE_BLURBS.classic },
      { name: "Elegant", blurb: ARCHETYPE_BLURBS.elegant },
    ]);
    expect(labels.secondary).toEqual(["Romantic"]);
    expect(labels.liked).toEqual(["Pastel", "Silk & satin"]);
    expect(labels.avoided).toEqual(["Quiet luxury"]);
  });
});
