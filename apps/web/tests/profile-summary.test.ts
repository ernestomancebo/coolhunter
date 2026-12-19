import { describe, expect, it } from "vitest";
import { genderLabel, locationSummary, sizesSummary } from "@/lib/profile-summary";
import { fromProfile } from "@/lib/sizes";

describe("profile summaries", () => {
  it("labels the gender, or None", () => {
    expect(genderLabel("non-binary")).toBe("Non-binary");
    expect(genderLabel(null)).toBeNull();
  });
  it("lists the classes that have sizes, or None", () => {
    expect(sizesSummary({})).toBeNull();
    const ui = fromProfile([
      { garment_class: "top", notation: "letter", value: "M" },
      { garment_class: "top", notation: "number", value: "18" },
    ]);
    expect(sizesSummary(ui)).toBe("Top M, 18");
  });
  it("names the country with its currency, or either alone, or None", () => {
    expect(locationSummary("ES", "EUR")).toEqual({
      country: { code: "ES", name: "Spain" },
      currency: "EUR",
    });
    expect(locationSummary(null, "EUR")).toEqual({ country: null, currency: "EUR" });
    expect(locationSummary(null, null)).toBeNull();
  });
});
