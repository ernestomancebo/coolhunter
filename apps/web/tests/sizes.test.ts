import { describe, expect, it } from "vitest";
import { fromProfile, summary, toPatch } from "@/lib/sizes";

// The API's classify_size (packages/api/src/coolhunter_api/domain/profile.py),
// copied so the notation sent always matches what the API would read.
const LETTER = /^(?:\d+X[SL]|X{1,4}[SL]|[SML])$/i;
const WAIST_LENGTH = /^\d{2,3}\s*[x/]\s*\d{2,3}$/i;
const classify = (value: string) =>
  LETTER.test(value.trim()) ? "letter" : WAIST_LENGTH.test(value.trim()) ? "waist_length" : "number";

describe("toPatch", () => {
  it("puts a bottom letter on pants, shorts and skirt and waist x length on pants only", () => {
    const patch = toPatch({ bottom: { letter: "M", waist: "30", length: "30" } });
    expect(patch.sizes).toEqual(
      expect.arrayContaining([
        { garment_class: "pants", notation: "letter", value: "M" },
        { garment_class: "shorts", notation: "letter", value: "M" },
        { garment_class: "skirt", notation: "letter", value: "M" },
        { garment_class: "pants", notation: "waist_length", value: "30x30" },
      ]),
    );
    expect(patch.sizes).toHaveLength(4);
    expect(patch.sizes.filter((s) => s.notation === "waist_length").map((s) => s.garment_class)).toEqual([
      "pants",
    ]);
  });

  it("puts a bottom number on pants, shorts and skirt", () => {
    const patch = toPatch({ bottom: { number: "8" } });
    expect(patch.sizes).toEqual([
      { garment_class: "pants", notation: "number", value: "8" },
      { garment_class: "shorts", notation: "number", value: "8" },
      { garment_class: "skirt", notation: "number", value: "8" },
    ]);
  });

  it("writes feet as a scale and a size on footwear", () => {
    expect(toPatch({ feet: { scale: "EU", size: "43" } }).sizes).toEqual([
      { garment_class: "footwear", notation: "number", value: "EU 43" },
    ]);
    expect(toPatch({ feet: { scale: "US", size: "9.5" } }).sizes).toEqual([
      { garment_class: "footwear", notation: "number", value: "US 9.5" },
    ]);
  });

  it("writes outer and top letters and numbers", () => {
    expect(toPatch({ outer: { letter: "L" }, top: { letter: "M", number: "18" } }).sizes).toEqual([
      { garment_class: "outer", notation: "letter", value: "L" },
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "top", notation: "number", value: "18" },
    ]);
  });

  it("clears every class the pickers own, so a value taken away is gone", () => {
    expect(toPatch({}).clear_sizes).toEqual(["outer", "top", "pants", "shorts", "skirt", "footwear"]);
    expect(toPatch({ top: { letter: "M" } }).clear_sizes).toEqual([
      "outer",
      "top",
      "pants",
      "shorts",
      "skirt",
      "footwear",
    ]);
  });

  it("skips a half-picked waist and length and a size without a scale", () => {
    expect(toPatch({ bottom: { waist: "30" }, feet: { size: "43" } }).sizes).toEqual([]);
  });

  it("sends values the API classifies as the notation sent", () => {
    const patch = toPatch({
      outer: { letter: "3XL", number: "40" },
      top: { letter: "XXS", number: "00" },
      bottom: { letter: "XL", number: "18", waist: "32", length: "34" },
      feet: { scale: "UK", size: "8.5" },
    });
    for (const size of patch.sizes) expect(classify(size.value)).toBe(size.notation);
  });
});

describe("fromProfile", () => {
  it("reads the pickers back from the stored sizes", () => {
    const ui = fromProfile([
      { garment_class: "outer", notation: "letter", value: "L" },
      { garment_class: "top", notation: "number", value: "18" },
      { garment_class: "pants", notation: "letter", value: "M" },
      { garment_class: "shorts", notation: "letter", value: "M" },
      { garment_class: "pants", notation: "waist_length", value: "30x30" },
      { garment_class: "footwear", notation: "number", value: "EU 43" },
      { garment_class: "dress", notation: "number", value: "10" },
    ]);
    expect(ui).toEqual({
      outer: { letter: "L" },
      top: { number: "18" },
      bottom: { letter: "M", waist: "30", length: "30" },
      feet: { scale: "EU", size: "43" },
    });
  });

  it("reads a 32/32 waist and length and falls back to shorts and skirt for bottom", () => {
    expect(
      fromProfile([
        { garment_class: "pants", notation: "waist_length", value: "32 / 34" },
        { garment_class: "skirt", notation: "number", value: "8" },
      ]),
    ).toEqual({ bottom: { waist: "32", length: "34", number: "8" } });
  });

  it("round-trips through toPatch", () => {
    const ui = { top: { letter: "M", number: "18" }, bottom: { letter: "M", waist: "30", length: "30" } };
    expect(fromProfile(toPatch(ui).sizes)).toEqual(ui);
  });

  it("ignores a footwear size it cannot read as a scale and a size", () => {
    expect(fromProfile([{ garment_class: "footwear", notation: "number", value: "43" }])).toEqual({});
  });
});

describe("summary", () => {
  it("lists the bottom letter and waist x length", () => {
    expect(summary("bottom", { bottom: { letter: "M", waist: "30", length: "30" } })).toBe("M, 30x30");
  });

  it("lists the top letter and number", () => {
    expect(summary("top", { top: { letter: "M", number: "18" } })).toBe("M, 18");
  });

  it("shows feet with its scale", () => {
    expect(summary("feet", { feet: { scale: "EU", size: "43" } })).toBe("EU 43");
  });

  it("is empty for a class with nothing picked", () => {
    expect(summary("outer", {})).toBe("");
    expect(summary("top", { top: {} })).toBe("");
  });
});
