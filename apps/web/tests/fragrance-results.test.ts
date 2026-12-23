import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FragranceResultsView } from "@/components/fragrance-results";
import {
  type FragranceDetail,
  type FragrancesPartData,
  mergedNotes,
  noteLine,
} from "@/lib/fragrances";

const part = (over: Partial<FragrancesPartData> = {}): FragrancesPartData => ({
  kind: "results",
  searchId: "s1",
  title: "Fragrance picks",
  items: [
    {
      id: "f1",
      house: "Maison",
      name: "Aqua",
      concentration: "EDP",
      reasons: ["Fresh like you asked"],
      status: "found",
      conflicts: [],
    },
  ],
  tasteUsed: [],
  generic: false,
  relaxed: false,
  nothingMatched: false,
  ...over,
});

const detail: FragranceDetail = {
  id: "f1",
  notes: ["bergamot", "cedar"],
  accords: [],
  projectionLabel: "Moderate",
  year: 2020,
  audience: null,
  url: "https://10ml.com/perfumes/aqua",
};

const render = (p: FragrancesPartData, details: FragranceDetail[] | null | "loading") =>
  renderToStaticMarkup(createElement(FragranceResultsView, { part: p, details }));

describe("FragranceResultsView", () => {
  it("shows house, concentration, name, reasons, notes, projection and the link", () => {
    const html = render(part(), [detail]);
    expect(html).toContain("Maison · EDP");
    expect(html).toContain("Aqua");
    expect(html).toContain('aria-label="Why it fits"');
    expect(html).toContain("Fresh like you asked");
    expect(html).toContain("bergamot · cedar");
    expect(html).toContain("Moderate");
    expect(html).toContain("Explore on 10ML");
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it("keeps house, name and reasons and drops the link when details failed", () => {
    const html = render(part(), null);
    expect(html).toContain("Maison");
    expect(html).toContain("Aqua");
    expect(html).toContain("Fresh like you asked");
    expect(html).not.toContain("Explore on 10ML");
  });

  it("shows a skeleton that honours reduced motion while loading", () => {
    expect(render(part(), "loading")).toContain("motion-reduce:animate-none");
  });

  it("says Also in the index for an item with no reasons", () => {
    const p = part();
    p.items[0] = { ...p.items[0]!, reasons: [] };
    const html = render(p, [detail]);
    expect(html).toContain("Also in the index");
    expect(html).not.toContain("Why it fits");
  });

  it("explains nothing matched, generic and relaxed searches", () => {
    expect(render(part({ nothingMatched: true }), null)).toMatch(/none of the picks match/i);
    expect(render(part({ generic: true }), null)).toContain(
      "Not tailored yet, tell me what you like",
    );
    expect(render(part({ relaxed: true }), null)).toMatch(/widened/i);
  });

  it("shows the credit once", () => {
    const p = part();
    p.items.push({ ...p.items[0]!, id: "f2", name: "Brume" });
    const html = render(p, null);
    expect(html.split("Data: 10ML Fragrance Index").length - 1).toBe(1);
  });

  it("flags an assumed concentration", () => {
    const p = part();
    p.items[0] = { ...p.items[0]!, status: "assumed_concentration" };
    expect(render(p, null)).toContain("Concentration assumed");
  });
});

describe("shared note logic", () => {
  it("prefers key notes, else the pyramid, without repeats", () => {
    expect(mergedNotes(["a", "b"], { top: ["x"], heart: null, base: null })).toEqual(["a", "b"]);
    expect(mergedNotes(null, { top: ["x", "y"], heart: ["y"], base: ["z"] })).toEqual([
      "x",
      "y",
      "z",
    ]);
    expect(mergedNotes(null, null)).toEqual([]);
    expect(noteLine(["a", "b"])).toBe("a · b");
  });
});
