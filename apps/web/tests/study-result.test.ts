import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StudyResult } from "@/components/profile/study-result";

const html = renderToStaticMarkup(
  createElement(StudyResult, {
    season: "Soft Autumn",
    palette: ["olive", "camel", "rust"],
    neutrals: ["cream", "taupe"],
    onConfirm: () => {},
    onRetake: () => {},
    onChangeAnswers: () => {},
  }),
);

describe("study result", () => {
  it("shows the season and both rows", () => {
    expect(html).toContain("Soft Autumn");
    expect(html).toContain(">Your colours<");
    expect(html).toContain(">Your neutrals<");
  });

  it("renders exactly one labelled swatch per palette and per neutral name", () => {
    expect(html.match(/data-swatch="/g)).toHaveLength(5);
    for (const name of ["olive", "camel", "rust", "cream", "taupe"]) {
      expect(html.match(new RegExp(`data-swatch="${name}"`, "g"))).toHaveLength(1);
      expect(html).toContain(`>${name}<`);
    }
    expect(html).toContain("#708238");
  });

  it("has the three actions", () => {
    expect(html).toContain(">Yes, that&#x27;s me<");
    expect(html).toContain(">Retake the photo<");
    expect(html).toContain(">Change my answers<");
  });
});
