import { existsSync } from "node:fs";
import { join } from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GenderCards } from "@/components/profile/gender-cards";
import * as icons from "@/components/profile/icons";

const html = renderToStaticMarkup(
  createElement(GenderCards, { value: "male", onChange: () => {} }),
);

describe("gender cards", () => {
  it("renders three labelled buttons and marks only the picked one pressed", () => {
    const buttons = html.match(/<button[^>]*>/g) ?? [];
    expect(buttons).toHaveLength(3);
    for (const label of ["Female", "Male", "Non-binary"]) expect(html).toContain(`>${label}<`);
    expect(buttons.filter((b) => b.includes('aria-pressed="true"'))).toHaveLength(1);
    expect(buttons.filter((b) => b.includes('aria-pressed="false"'))).toHaveLength(2);
    expect(buttons[1]).toContain('aria-pressed="true"');
  });

  it("marks none pressed when no gender is picked", () => {
    const empty = renderToStaticMarkup(
      createElement(GenderCards, { value: null, onChange: () => {} }),
    );
    expect(empty).not.toContain('aria-pressed="true"');
  });

  it("shows each face as a decorative image served from /onboarding/faces", () => {
    for (const name of ["female", "male", "non-binary"]) {
      expect(html).toContain(`src="/onboarding/faces/${name}.svg"`);
      expect(existsSync(join(process.cwd(), "public", "onboarding", "faces", `${name}.svg`))).toBe(
        true,
      );
    }
    expect(html.match(/alt=""/g)).toHaveLength(3);
  });

  it("has no emoji", () => {
    expect(html).not.toMatch(/\p{Extended_Pictographic}/u);
  });
});

describe("icons", () => {
  it("exports the outerwear icon and the Phosphor duotone garment icons", () => {
    for (const name of ["OuterIcon", "TShirt", "Pants", "Sneaker"])
      expect(name in icons).toBe(true);
    const svg = renderToStaticMarkup(createElement(icons.OuterIcon, { className: "size-8" }));
    expect(svg).toContain("<svg");
    expect(svg).toContain("size-8");
  });
});
