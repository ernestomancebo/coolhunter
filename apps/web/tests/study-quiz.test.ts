import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StudyQuiz } from "@/components/profile/study-quiz";

const render = (value: { jewellery: "gold" | null; tan: "tans" | null }) =>
  renderToStaticMarkup(createElement(StudyQuiz, { value, onChange: () => {}, onDone: () => {} }));

const seeButton = (html: string) => html.match(/<button[^>]*>(?:(?!<\/button>).)*See my colours<\/button>/s)![0];

describe("study quiz", () => {
  it("renders the two rows of cards, Not sure in each", () => {
    const html = render({ jewellery: null, tan: null });
    for (const label of ["Gold", "Silver", "Tan", "Burn"]) expect(html).toContain(`>${label}<`);
    expect(html.match(/>Both</g)).toHaveLength(2);
    expect(html.match(/>Not sure</g)).toHaveLength(2);
    expect(html.indexOf("data-row=\"jewellery\"")).toBeLessThan(html.indexOf("data-row=\"tan\""));
  });

  it("disables See my colours until both rows are answered", () => {
    expect(seeButton(render({ jewellery: "gold", tan: null }))).toContain('disabled=""');
    expect(seeButton(render({ jewellery: null, tan: "tans" }))).toContain('disabled=""');
    expect(seeButton(render({ jewellery: "gold", tan: "tans" }))).not.toContain('disabled=""');
  });

  it("marks only the picked cards pressed", () => {
    const html = render({ jewellery: "gold", tan: "tans" });
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(2);
  });
});
