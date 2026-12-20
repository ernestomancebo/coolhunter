import { describe, expect, it } from "vitest";
import { colourSwatch, quizIcon } from "@/lib/style-quiz-art";
import manifest from "@/lib/style-quiz-manifest.json";

describe("quizIcon", () => {
  it("gives every option of questions 1 to 4 its own meaningful icon", () => {
    const ids = Object.keys(manifest).filter((id) =>
      ["appearance.", "outfit.", "silhouette.", "details."].some((q) => id.startsWith(q)),
    );
    expect(ids).toHaveLength(28);
    const icons = ids.map((id) => quizIcon(id));
    expect(icons.every((icon) => icon !== null)).toBe(true);
    // No two options of one question share a picture.
    for (const q of ["appearance.", "outfit.", "silhouette.", "details."]) {
      const inQuestion = ids.filter((id) => id.startsWith(q)).map((id) => quizIcon(id));
      expect(new Set(inQuestion).size).toBe(inQuestion.length);
    }
  });

  it("does not reuse one question's icon for another's option", () => {
    expect(quizIcon("appearance.sporty")).toBe("Sneaker");
    expect(quizIcon("appearance.classic")).toBe("Infinity");
    expect(quizIcon("appearance.creative")).toBe("Sunglasses");
    expect(quizIcon("appearance.magnetic")).toBe("SketchLogo");
    expect(quizIcon("outfit.classic")).toBe("Watch");
    expect(quizIcon("silhouette.classic")).toBe("Ruler");
    expect(quizIcon("details.classic")).toBe("GridFour");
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
