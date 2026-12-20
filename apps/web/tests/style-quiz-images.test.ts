import { describe, expect, it } from "vitest";
import { materialTexture, styleQuizImage } from "@/lib/style-quiz-images";

const MATERIALS = [
  "leather",
  "denim",
  "cotton",
  "linen",
  "wool",
  "cashmere",
  "silk-satin",
  "velvet",
  "lace",
  "technical",
];

describe("styleQuizImage", () => {
  it("returns the manifest alt and a null src for a known id", () => {
    expect(styleQuizImage("materials.denim", "Denim")).toEqual({
      src: null,
      alt: "Placeholder for Denim",
    });
  });

  it("builds a fallback alt from the label for an unknown id", () => {
    expect(styleQuizImage("nope.nothing", "Mystery")).toEqual({
      src: null,
      alt: "Placeholder for Mystery",
    });
  });
});

describe("materialTexture", () => {
  it.each(MATERIALS)("has a texture for %s", (slug) => {
    expect(materialTexture(`materials.${slug}`)).toBeTruthy();
  });

  it("is null for any other id", () => {
    expect(materialTexture("appearance.sporty")).toBeNull();
    expect(materialTexture("materials.unknown")).toBeNull();
  });
});
