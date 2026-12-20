import { describe, expect, it } from "vitest";
import { colourSwatch, quizIcon } from "@/lib/style-quiz-art";
import manifest from "@/lib/style-quiz-manifest.json";

describe("quizIcon", () => {
  it("maps the appearance, silhouette and details options by archetype", () => {
    expect(quizIcon("appearance.sporty")).toBe("barbell");
    expect(quizIcon("silhouette.elegant")).toBe("diamond");
    expect(quizIcon("details.magnetic")).toBe("magnet");
  });

  it("gives outfits garment icons", () => {
    expect(quizIcon("outfit.sporty")).toBe("sneaker");
    expect(quizIcon("outfit.magnetic")).toBe("handbag");
  });

  it("has no icon for other questions or unknown ids", () => {
    expect(quizIcon("colours.neutral")).toBeNull();
    expect(quizIcon("aesthetics.gothic")).toBeNull();
    expect(quizIcon("appearance.unknown")).toBeNull();
    expect(quizIcon("nope")).toBeNull();
  });
});

describe("colourSwatch", () => {
  it("covers every colour option in the manifest and nothing else", () => {
    for (const id of Object.keys(manifest)) {
      expect(colourSwatch(id) !== null).toBe(id.startsWith("colours."));
    }
  });
});
