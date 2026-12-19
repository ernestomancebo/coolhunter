import { describe, expect, it } from "vitest";
import { sizesChange } from "@/lib/profile-edits";

describe("sizesChange", () => {
  it("is null when nothing differs from the saved sizes", () => {
    expect(sizesChange({}, [])).toBeNull();
    expect(
      sizesChange({ top: { letter: "M" } }, [
        { garment_class: "top", notation: "letter", value: "M" },
      ]),
    ).toBeNull();
  });
  it("is the patch when something differs", () => {
    expect(sizesChange({ top: { letter: "M" } }, [])).toEqual({
      sizes: [{ garment_class: "top", notation: "letter", value: "M" }],
      clear_sizes: ["top"],
    });
  });
});
