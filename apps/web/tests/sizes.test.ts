import { describe, expect, it } from "vitest";
import type { SizeView } from "@/lib/profile";
import { fromProfile, summary, toPatch } from "@/lib/sizes";

// The API's classify_size (packages/api/src/coolhunter_api/domain/profile.py),
// copied so the notation sent always matches what the API would read.
const LETTER = /^(?:\d+X[SL]|X{1,4}[SL]|[SML])$/i;
const WAIST_LENGTH = /^\d{2,3}\s*[x/]\s*\d{2,3}$/i;
const classify = (value: string) =>
  LETTER.test(value.trim())
    ? "letter"
    : WAIST_LENGTH.test(value.trim())
      ? "waist_length"
      : "number";

// Applies a PATCH the way the API does (profile_settings._apply): every class in
// clear_sizes is dropped first, then each size replaces the one of its
// (class, notation).
function apply(current: SizeView[], patch: ReturnType<typeof toPatch>): SizeView[] {
  let out = current.filter((s) => !patch.clear_sizes.includes(s.garment_class));
  for (const size of patch.sizes) {
    const other = (s: SizeView) =>
      s.garment_class !== size.garment_class || s.notation !== size.notation;
    out = [...out.filter(other), size];
  }
  return out;
}

const sorted = (sizes: SizeView[]) =>
  [...sizes].sort((a, b) =>
    `${a.garment_class}.${a.notation}`.localeCompare(`${b.garment_class}.${b.notation}`),
  );

describe("toPatch", () => {
  it("puts a bottom letter on pants, shorts and skirt and waist x length on pants only", () => {
    const patch = toPatch({ bottom: { letter: "M", waist: "30", length: "30" } }, []);
    expect(patch.sizes).toEqual(
      expect.arrayContaining([
        { garment_class: "pants", notation: "letter", value: "M" },
        { garment_class: "shorts", notation: "letter", value: "M" },
        { garment_class: "skirt", notation: "letter", value: "M" },
        { garment_class: "pants", notation: "waist_length", value: "30x30" },
      ]),
    );
    expect(patch.sizes).toHaveLength(4);
    expect(
      patch.sizes.filter((s) => s.notation === "waist_length").map((s) => s.garment_class),
    ).toEqual(["pants"]);
    expect(patch.clear_sizes).toEqual(["pants", "shorts", "skirt"]);
  });

  it("puts a bottom number on pants, shorts and skirt", () => {
    const patch = toPatch({ bottom: { number: "8" } }, []);
    expect(patch.sizes).toEqual([
      { garment_class: "pants", notation: "number", value: "8" },
      { garment_class: "shorts", notation: "number", value: "8" },
      { garment_class: "skirt", notation: "number", value: "8" },
    ]);
  });

  it("writes feet as a scale and a size on footwear", () => {
    expect(toPatch({ feet: { scale: "EU", size: "43" } }, []).sizes).toEqual([
      { garment_class: "footwear", notation: "number", value: "EU 43" },
    ]);
    expect(toPatch({ feet: { scale: "US", size: "9.5" } }, []).sizes).toEqual([
      { garment_class: "footwear", notation: "number", value: "US 9.5" },
    ]);
  });

  it("writes outer and top letters and numbers", () => {
    expect(
      toPatch({ outer: { letter: "L" }, top: { letter: "M", number: "18" } }, []).sizes,
    ).toEqual([
      { garment_class: "outer", notation: "letter", value: "L" },
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "top", notation: "number", value: "18" },
    ]);
  });

  it("skips a half-picked waist and length and a size without a scale", () => {
    expect(toPatch({ bottom: { waist: "30" }, feet: { size: "43" } }, [])).toEqual({
      sizes: [],
      clear_sizes: [],
    });
  });

  it("sends values the API classifies as the notation sent", () => {
    const patch = toPatch(
      {
        outer: { letter: "3XL", number: "40" },
        top: { letter: "XXS", number: "00" },
        bottom: { letter: "XL", number: "18", waist: "32", length: "34" },
        feet: { scale: "UK", size: "8.5" },
      },
      [],
    );
    for (const size of patch.sizes) expect(classify(size.value)).toBe(size.notation);
  });

  it("emits nothing for a class the user did not change", () => {
    const current: SizeView[] = [
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "pants", notation: "waist_length", value: "32/32" },
    ];
    expect(toPatch(fromProfile(current), current)).toEqual({ sizes: [], clear_sizes: [] });
  });

  it("keeps pants M and shorts L when only Top changes", () => {
    const current: SizeView[] = [
      { garment_class: "pants", notation: "letter", value: "M" },
      { garment_class: "shorts", notation: "letter", value: "L" },
    ];
    const ui = { ...fromProfile(current), top: { letter: "S" } };
    const patch = toPatch(ui, current);
    const top: SizeView = { garment_class: "top", notation: "letter", value: "S" };
    expect(patch).toEqual({ sizes: [top], clear_sizes: ["top"] });
    expect(sorted(apply(current, patch))).toEqual(sorted([...current, top]));
  });

  it("writes a changed Bottom letter to pants, shorts and skirt", () => {
    const current: SizeView[] = [
      { garment_class: "pants", notation: "letter", value: "M" },
      { garment_class: "shorts", notation: "letter", value: "L" },
    ];
    const patch = toPatch({ bottom: { letter: "XL" } }, current);
    expect(patch.clear_sizes).toEqual(["pants", "shorts", "skirt"]);
    expect(sorted(apply(current, patch))).toEqual(
      sorted([
        { garment_class: "pants", notation: "letter", value: "XL" },
        { garment_class: "shorts", notation: "letter", value: "XL" },
        { garment_class: "skirt", notation: "letter", value: "XL" },
      ]),
    );
  });

  it("keeps the stored shorts and skirt letters when only the waist changes", () => {
    const current: SizeView[] = [
      { garment_class: "pants", notation: "letter", value: "M" },
      { garment_class: "pants", notation: "waist_length", value: "30x30" },
      { garment_class: "shorts", notation: "letter", value: "L" },
      { garment_class: "skirt", notation: "number", value: "8" },
    ];
    const ui = { bottom: { ...fromProfile(current).bottom, waist: "32" } };
    const after = apply(current, toPatch(ui, current));
    expect(sorted(after)).toEqual(
      sorted([
        { garment_class: "pants", notation: "letter", value: "M" },
        { garment_class: "pants", notation: "waist_length", value: "32x30" },
        { garment_class: "shorts", notation: "letter", value: "L" },
        { garment_class: "skirt", notation: "number", value: "8" },
      ]),
    );
  });

  it("keeps a stored 32/32 as written when the waist and length did not change", () => {
    const current: SizeView[] = [
      { garment_class: "pants", notation: "waist_length", value: "32/32" },
      { garment_class: "pants", notation: "letter", value: "M" },
    ];
    const ui = { bottom: { ...fromProfile(current).bottom, letter: "L" } };
    expect(apply(current, toPatch(ui, current))).toContainEqual(current[0]);
  });

  it("keeps a pants W32 L34 and a footwear 43 the pickers cannot show", () => {
    const current: SizeView[] = [
      { garment_class: "pants", notation: "waist_length", value: "W32 L34" },
      { garment_class: "footwear", notation: "number", value: "43" },
    ];
    const ui = { bottom: { letter: "M" }, feet: { scale: "EU" as const } };
    const after = apply(current, toPatch(ui, current));
    expect(after).toContainEqual(current[0]);
    expect(after).toContainEqual(current[1]);
    expect(after).toContainEqual({ garment_class: "pants", notation: "letter", value: "M" });
  });

  it("replaces a footwear 43 when the user picks a footwear size", () => {
    const current: SizeView[] = [{ garment_class: "footwear", notation: "number", value: "43" }];
    const after = apply(current, toPatch({ feet: { scale: "EU", size: "43" } }, current));
    expect(after).toEqual([{ garment_class: "footwear", notation: "number", value: "EU 43" }]);
  });

  it("clears a class whose last value was taken away, and nothing else", () => {
    const current: SizeView[] = [
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "outer", notation: "letter", value: "L" },
    ];
    expect(toPatch({ ...fromProfile(current), top: {} }, current)).toEqual({
      sizes: [],
      clear_sizes: ["top"],
    });
  });

  it("round-trips: the saved profile reads back as the new pickers", () => {
    const current: SizeView[] = [
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "pants", notation: "letter", value: "M" },
      { garment_class: "shorts", notation: "letter", value: "M" },
      { garment_class: "skirt", notation: "letter", value: "M" },
      { garment_class: "footwear", notation: "number", value: "EU 42" },
    ];
    const next = {
      top: { number: "18" },
      bottom: { letter: "L", waist: "30", length: "32" },
      feet: { scale: "US" as const, size: "9.5" },
      outer: { letter: "XL" },
    };
    expect(fromProfile(apply(current, toPatch(next, current)))).toEqual(next);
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
    const ui = {
      top: { letter: "M", number: "18" },
      bottom: { letter: "M", waist: "30", length: "30" },
    };
    expect(fromProfile(toPatch(ui, []).sizes)).toEqual(ui);
  });

  it("ignores a footwear size it cannot read as a scale and a size", () => {
    expect(fromProfile([{ garment_class: "footwear", notation: "number", value: "43" }])).toEqual(
      {},
    );
  });
});

describe("summary", () => {
  it("lists the bottom letter and waist x length", () => {
    expect(summary("bottom", { bottom: { letter: "M", waist: "30", length: "30" } })).toBe(
      "M, 30x30",
    );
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
