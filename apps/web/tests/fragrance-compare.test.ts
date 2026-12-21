import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FragranceCompareView } from "@/components/fragrance-compare";
import { compareNotes } from "@/lib/fragrance-compare";
import type { FragranceDetail, FragrancesPartData } from "@/lib/fragrances";

const set = (id: string, notes: string[], accords: string[] = []) => ({ id, notes, accords });

describe("compareNotes", () => {
  it("finds shared notes and notes only one has, for two sets", () => {
    const r = compareNotes([set("a", ["Rose", "Musk"]), set("b", ["musk", "Cedar"])]);
    expect(r.comparable).toBe(true);
    expect(r.shared).toEqual(["Musk"]);
    expect(r.only).toEqual({ a: ["Rose"], b: ["Cedar"] });
  });

  it("shares only what every set has, for three sets", () => {
    const r = compareNotes([
      set("a", ["rose", "musk", "iris"]),
      set("b", ["musk", "iris"]),
      set("c", ["musk", "cedar"]),
    ]);
    expect(r.shared).toEqual(["musk"]);
    expect(r.only).toEqual({ a: ["rose"], b: [], c: ["cedar"] });
  });

  it("lists a note held by two of three sets in no only row and not as shared", () => {
    const r = compareNotes([set("a", ["iris", "x"]), set("b", ["iris"]), set("c", ["musk"])]);
    expect(r.shared).toEqual([]);
    expect(r.only).toEqual({ a: ["x"], b: [], c: ["musk"] });
  });

  it("is not comparable when one of three has no notes", () => {
    const r = compareNotes([set("a", ["rose"]), set("b", ["rose"]), set("c", [])]);
    expect(r.comparable).toBe(false);
    expect(r.shared).toEqual([]);
    expect(r.only).toEqual({});
  });

  it("trims and keeps the first casing", () => {
    const r = compareNotes([set("a", [" Rose "]), set("b", ["ROSE"])]);
    expect(r.shared).toEqual(["Rose"]);
  });

  it("is not comparable when fewer than two sets have notes", () => {
    const r = compareNotes([set("a", ["rose"]), set("b", [])]);
    expect(r.comparable).toBe(false);
    expect(r.shared).toEqual([]);
    expect(r.only).toEqual({});
  });

  it("shares accords", () => {
    const r = compareNotes([set("a", [], ["Woody", "Fresh"]), set("b", [], ["woody"])]);
    expect(r.sharedAccords).toEqual(["Woody"]);
  });
});

const part: FragrancesPartData = {
  kind: "compare",
  searchId: "c1",
  title: "Aqua and Terra",
  items: [
    {
      id: "f1",
      house: "Maison",
      name: "Aqua",
      concentration: "EDP",
      reasons: [],
      status: "found",
      conflicts: ["Different house than you said"],
    },
    {
      id: "f2",
      house: "Atelier",
      name: "Terra",
      concentration: null,
      reasons: [],
      status: "assumed_concentration",
      conflicts: [],
    },
  ],
  tasteUsed: [],
  generic: false,
  relaxed: false,
  nothingMatched: false,
};

const d = (id: string, notes: string[]): FragranceDetail => ({
  id,
  notes,
  accords: ["woody"],
  projectionLabel: "Moderate",
  year: 2020,
  audience: null,
  url: `https://10ml.com/perfumes/${id}`,
});

const render = (details: FragranceDetail[] | null | "loading") =>
  renderToStaticMarkup(createElement(FragranceCompareView, { part, details }));

describe("FragranceCompareView", () => {
  it("uses real headers with scope", () => {
    const html = render([d("f1", ["rose", "musk"]), d("f2", ["musk", "cedar"])]);
    expect(html).toContain("<table");
    expect(html).toContain('<th scope="col"');
    expect(html).toContain('<th scope="row"');
    expect(html).toContain("Shared notes");
    expect(html).toContain("Notes only this has");
    expect(html).toContain("rose");
    expect(html).toContain("Different house than you said");
  });

  it("flags an assumed concentration", () => {
    expect(render([d("f1", ["a"]), d("f2", ["b"])])).toContain("Concentration assumed");
  });

  it("with no details shows names and houses without a notes table", () => {
    const html = render(null);
    expect(html).toContain("Maison");
    expect(html).toContain("Terra");
    expect(html).toContain("Details are not available right now");
    expect(html).not.toContain("<table");
    expect(html).toContain("10ML");
  });

  it("treats details for none of the shown items as unavailable", () => {
    const html = render([d("elsewhere", ["rose"])]);
    expect(html).toContain("Details are not available right now");
    expect(html).not.toContain("<table");
  });

  it("invents no shared line when one note list is missing", () => {
    const html = render([d("f1", ["rose"]), d("f2", [])]);
    expect(html).not.toContain("Shared notes");
  });

  it("shows a hidden skeleton and the names while loading", () => {
    const html = render("loading");
    expect(html).toContain("Terra");
    expect(html).not.toContain("md:hidden");
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("motion-reduce:animate-none");
  });

  it("shows the credit and only the validated link", () => {
    const html = render([d("f1", ["a"]), d("f2", ["b"])]);
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("https://10ml.com/perfumes/f1");
  });
});

describe("FragranceCompareView partial details", () => {
  it("shows Not listed for the fragrance with no notes and no shared or only rows", () => {
    const html = render([d("f1", ["rose"]), { ...d("f2", []), accords: [] }]);
    expect(html).not.toContain("Shared notes");
    expect(html).not.toContain("Notes only this has");
    expect(html).toContain("Not listed");
    expect(html).not.toContain(">None<");
  });
});
