import { describe, expect, it } from "vitest";
import type { Gender } from "@/lib/profile";
import {
  FOOTWEAR_TABLES,
  SIZE_TABLES,
  footwearOptions,
  sizeKey,
  sizeOptions,
  type FootwearScale,
} from "@/lib/size-systems";
import type { UiClass } from "@/lib/sizes";

const CLASSES: UiClass[] = ["outer", "top", "bottom", "feet"];
const SCALES: FootwearScale[] = ["EU", "US", "UK"];
const GENDERS: (Gender | null)[] = ["female", "male", "non-binary", null];

const ascending = (values: readonly string[]) =>
  values.every((v, i, all) => i === 0 || sizeKey(all[i - 1] ?? "") < sizeKey(v));

describe("size tables", () => {
  it("every published table is non-empty and strictly ascending", () => {
    const tables = [...Object.values(SIZE_TABLES), ...Object.values(FOOTWEAR_TABLES)];
    expect(tables.length).toBeGreaterThan(0);
    for (const table of tables) {
      expect(table.length).toBeGreaterThan(0);
      expect(ascending(table)).toBe(true);
    }
  });

  it("every option list is ascending for every gender", () => {
    for (const gender of GENDERS) {
      for (const cls of CLASSES) {
        const o = sizeOptions(gender, cls);
        for (const list of [o.letters, o.numbers, o.waists, o.lengths])
          expect(ascending(list)).toBe(true);
      }
      for (const scale of SCALES) expect(ascending(footwearOptions(gender, scale))).toBe(true);
    }
  });

  it("orders letters from smallest to largest", () => {
    expect(sizeKey("XXS")).toBeLessThan(sizeKey("XS"));
    expect(sizeKey("XL")).toBeLessThan(sizeKey("XXL"));
    expect(sizeKey("XXL")).toBeLessThan(sizeKey("3XL"));
    expect(sizeKey("00")).toBeLessThan(sizeKey("0"));
  });
});

describe("sizeOptions", () => {
  it("gives letters and numbers for outer and top, and no waist or length", () => {
    for (const cls of ["outer", "top"] as const) {
      const o = sizeOptions("female", cls);
      expect(o.letters).toContain("M");
      expect(o.numbers.length).toBeGreaterThan(0);
      expect(o.waists).toEqual([]);
      expect(o.lengths).toEqual([]);
    }
  });

  it("gives waists and lengths for bottom", () => {
    const o = sizeOptions("male", "bottom");
    expect(o.waists).toContain("32");
    expect(o.lengths).toContain("32");
  });

  it("gives no clothing sizes for feet", () => {
    expect(sizeOptions("male", "feet")).toEqual({
      letters: [],
      numbers: [],
      waists: [],
      lengths: [],
    });
  });

  it("gives non-binary and unset users every female and male option", () => {
    for (const cls of CLASSES) {
      const female = sizeOptions("female", cls);
      const male = sizeOptions("male", cls);
      for (const gender of ["non-binary", null] as const) {
        const all = sizeOptions(gender, cls);
        for (const key of ["letters", "numbers", "waists", "lengths"] as const) {
          expect(all[key]).toEqual(expect.arrayContaining([...female[key], ...male[key]]));
          expect(new Set(all[key]).size).toBe(all[key].length);
        }
      }
    }
  });
});

describe("footwearOptions", () => {
  it("uses half sizes in the US and UK scales", () => {
    expect(footwearOptions("female", "US")).toContain("7.5");
    expect(footwearOptions("male", "UK")).toContain("8.5");
  });

  it("gives non-binary and unset users every female and male size", () => {
    for (const scale of SCALES) {
      const both = [...footwearOptions("female", scale), ...footwearOptions("male", scale)];
      for (const gender of ["non-binary", null] as const) {
        const all = footwearOptions(gender, scale);
        expect(all).toEqual(expect.arrayContaining(both));
        expect(new Set(all).size).toBe(all.length);
      }
    }
  });
});
