import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SizeCards } from "@/components/profile/size-cards";
import {
  canWiden,
  numberGroups,
  outsideOwnTable,
  pickedValue,
  pickerGender,
  setSlot,
} from "@/lib/size-pickers";
import { sizeOptions } from "@/lib/size-systems";
import type { Gender } from "@/lib/profile";
import type { UiClass, UiSizes } from "@/lib/sizes";

const render = (props: { gender?: Gender | null; value?: UiSizes; initialOpen?: UiClass | null }) =>
  renderToStaticMarkup(
    createElement(SizeCards, {
      gender: props.gender ?? null,
      value: props.value ?? {},
      onChange: () => {},
      ...props,
    }),
  );

describe("size cards", () => {
  it("renders the four class cards", () => {
    const html = render({});
    for (const label of ["Outerwear", "Top", "Bottom", "Feet"])
      expect(html).toContain(`>${label}<`);
  });

  it("lists the picked values under each card and None for an empty class", () => {
    const html = render({ value: { top: { letter: "M", number: "18" } } });
    expect(html).toContain(">M, 18<");
    expect(html.match(/>None</g)!.length).toBeGreaterThanOrEqual(3);
  });

  it("opens no class by default and renders only the open class's picker", () => {
    expect(render({})).not.toContain("data-picker=");
    expect(render({ initialOpen: "top" }).match(/data-picker="/g)).toHaveLength(1);
    expect(render({ initialOpen: "feet" })).toContain('data-picker="feet"');
    expect(render({ initialOpen: "feet" })).not.toContain('data-picker="top"');
    expect(render({ initialOpen: null })).not.toContain("data-picker=");
  });

  it("keeps the picker on the cards' row and scrolls sideways instead of wrapping below them", () => {
    const html = render({ initialOpen: "bottom" });
    const row = html.match(/<div[^>]*data-size-row[^>]*>/)![0];
    expect(row).not.toContain("flex-wrap");
    expect(row).toContain("flex-nowrap");
    const scroller = html.match(/<div[^>]*data-size-scroll[^>]*>/)![0];
    expect(scroller).toContain("overflow-x-auto");
    expect(scroller).toContain("max-w-full");
    expect(html.match(/<div[^>]*data-picker="bottom"[^>]*>/)![0]).toContain("shrink-0");
  });

  it("opens the picker straight after the selected card, before the cards that follow it", () => {
    const html = render({ initialOpen: "top" });
    const at = (needle: string) => html.indexOf(needle);
    expect(at("Top</span>")).toBeLessThan(at('data-picker="top"'));
    expect(at('data-picker="top"')).toBeLessThan(at("Bottom</span>"));
    expect(at('data-picker="top"')).toBeLessThan(at("Feet</span>"));
    const feet = render({ initialOpen: "feet" });
    expect(feet.indexOf("Feet</span>")).toBeLessThan(feet.indexOf('data-picker="feet"'));
    expect(feet.indexOf("Bottom</span>")).toBeLessThan(feet.indexOf('data-picker="feet"'));
  });

  it("marks the open class's card active and the picker element overflow-hidden whitespace-nowrap", () => {
    const html = render({ initialOpen: "bottom" });
    const picker = html.match(/<div[^>]*data-picker="bottom"[^>]*>/)![0];
    expect(picker).toContain("overflow-hidden");
    expect(picker).toContain("whitespace-nowrap");
    expect(html.match(/<button[^>]*aria-expanded="true"[^>]*>/g)).toHaveLength(1);
  });

  it("offers waist and length pickers for Bottom and a scale picker for Feet", () => {
    const bottom = render({ initialOpen: "bottom", gender: "male" });
    for (const col of ["Letters", "Numbers", "Waist", "Length"])
      expect(bottom).toContain(`>${col}<`);
    const feet = render({ initialOpen: "feet", gender: "male" });
    expect(feet).toContain(">Scale<");
    expect(feet).toContain(">EU<");
    expect(feet).not.toContain(">Waist<");
  });

  it("shows the feet number picker once a scale is picked, in that scale's range", () => {
    const html = render({
      initialOpen: "feet",
      gender: "male",
      value: { feet: { scale: "US", size: "9.5" } },
    });
    expect(html).toContain(">9.5<");
    expect(html).toContain(">Size<");
  });

  it("gives every picker a None option and marks the picked value pressed", () => {
    const html = render({ initialOpen: "top", gender: "female", value: { top: { letter: "M" } } });
    expect(html.match(/>None</g)!.length).toBeGreaterThanOrEqual(4);
    expect(html).toMatch(/<button[^>]*aria-pressed="true"[^>]*>(<[^>]*>)*M</);
  });

  it("splits the numbers into US women's and EU men's groups for non-binary and unset gender", () => {
    for (const gender of ["non-binary", null] as const) {
      const html = render({ initialOpen: "top", gender });
      expect(html).toContain("US women&#x27;s");
      expect(html).toContain("EU men&#x27;s");
    }
    for (const gender of ["female", "male"] as const) {
      const html = render({ initialOpen: "top", gender });
      expect(html).not.toContain("women&#x27;s");
      expect(html).not.toContain("men&#x27;s");
    }
  });

  it("points each card at its summary line", () => {
    const html = render({ value: { top: { letter: "M" } } });
    for (const cls of ["outer", "top", "bottom", "feet"]) {
      expect(html).toContain(`aria-describedby="size-summary-${cls}"`);
      expect(html).toContain(`id="size-summary-${cls}"`);
    }
  });

  it("has no emoji", () => {
    for (const cls of ["outer", "top", "bottom", "feet"] as const) {
      expect(render({ initialOpen: cls, gender: null })).not.toMatch(/\p{Extended_Pictographic}/u);
    }
  });
});

describe("setSlot", () => {
  it("keeps a footwear size picked in the same step as its scale, but drops one from another scale", () => {
    expect(setSlot({}, "feet", { scale: "EU", size: "43" })).toEqual({
      feet: { scale: "EU", size: "43" },
    });
    expect(setSlot({ feet: { scale: "EU", size: "43" } }, "feet", { scale: "US" })).toEqual({
      feet: { scale: "US" },
    });
  });

  it("sets a value and keeps the other slots", () => {
    expect(
      setSlot({ top: { letter: "M" }, feet: { scale: "EU", size: "43" } }, "top", { number: "18" }),
    ).toEqual({
      top: { letter: "M", number: "18" },
      feet: { scale: "EU", size: "43" },
    });
  });

  it("clears a slot with undefined and drops a class that ends up empty", () => {
    expect(setSlot({ top: { letter: "M" } }, "top", { letter: undefined })).toEqual({});
    expect(setSlot({ top: { letter: "M", number: "18" } }, "top", { letter: undefined })).toEqual({
      top: { number: "18" },
    });
  });

  it("does not mutate its input", () => {
    const input: UiSizes = { top: { letter: "M" } };
    setSlot(input, "top", { letter: "L" });
    expect(input).toEqual({ top: { letter: "M" } });
  });

  it("drops the shoe size when the scale changes, and the whole feet entry when the scale is cleared", () => {
    expect(setSlot({ feet: { scale: "EU", size: "43" } }, "feet", { scale: "US" })).toEqual({
      feet: { scale: "US" },
    });
    expect(setSlot({ feet: { scale: "EU", size: "43" } }, "feet", { scale: undefined })).toEqual(
      {},
    );
  });
});

describe("numberGroups", () => {
  it("returns one unlabelled group for a single gender", () => {
    const numbers = sizeOptions("female", "top").numbers;
    expect(numberGroups("female", "top", numbers)).toEqual([{ label: null, values: numbers }]);
    expect(numberGroups("male", "bottom", sizeOptions("male", "bottom").numbers)).toHaveLength(1);
  });

  it("splits the union into women's US (00 to 20) and men's EU (40 to 64)", () => {
    const groups = numberGroups("non-binary", "top", sizeOptions("non-binary", "top").numbers);
    expect(groups.map((g) => g.label)).toEqual(["US women's", "EU men's"]);
    const [women = [], men = []] = groups.map((g) => g.values);
    expect([women[0], women.at(-1)]).toEqual(["00", "20"]);
    expect([men[0], men.at(-1)]).toEqual(["40", "64"]);
    expect(numberGroups(null, "bottom", sizeOptions(null, "bottom").numbers)).toHaveLength(2);
  });
});

describe("numberGroups over the real tables", () => {
  it("puts every number option in exactly one group, for every gender and class", () => {
    for (const gender of ["female", "male", "non-binary", null] as const) {
      for (const cls of ["outer", "top", "bottom"] as const) {
        const numbers = sizeOptions(gender, cls).numbers;
        const placed = numberGroups(gender, cls, numbers).flatMap((g) => g.values);
        expect(placed.toSorted()).toEqual(numbers.toSorted());
      }
    }
  });
});

describe("pickedValue", () => {
  it("picks a new value and clears one picked again", () => {
    expect(pickedValue(undefined, "M")).toBe("M");
    expect(pickedValue("S", "M")).toBe("M");
    expect(pickedValue("M", "M")).toBeUndefined();
  });

  it("clearing the feet scale by re-click drops the shoe size too", () => {
    const patch = { scale: pickedValue("EU", "EU") as undefined };
    expect(setSlot({ feet: { scale: "EU", size: "43" } }, "feet", patch)).toEqual({});
    expect(
      setSlot({ feet: { scale: "EU", size: "43" } }, "feet", { size: pickedValue("43", "43") }),
    ).toEqual({ feet: { scale: "EU" } });
  });
});

describe("show all sizes", () => {
  it("offers the control only to female and male users", () => {
    expect(canWiden("female")).toBe(true);
    expect(canWiden("male")).toBe(true);
    expect(canWiden("non-binary")).toBe(false);
    expect(canWiden(null)).toBe(false);
  });

  it("widens to the union used for non-binary and unset", () => {
    expect(pickerGender("female", true)).toBeNull();
    expect(pickerGender("female", false)).toBe("female");
    const own = sizeOptions("female", "top").numbers;
    const wide = sizeOptions(pickerGender("female", true), "top").numbers;
    expect(wide).toEqual(sizeOptions(null, "top").numbers);
    expect(wide).toContain("40");
    expect(own).not.toContain("40");
    expect(numberGroups(pickerGender("female", true), "top", wide).map((g) => g.label)).toEqual([
      "US women's",
      "EU men's",
    ]);
  });

  it("knows a stored value outside the user's own table", () => {
    expect(outsideOwnTable("female", "top", { number: "42" })).toBe(true);
    expect(outsideOwnTable("female", "top", { number: "10", letter: "M" })).toBe(false);
    expect(outsideOwnTable("male", "bottom", { waist: "24" })).toBe(true);
    expect(outsideOwnTable("male", "feet", { scale: "US", size: "4" })).toBe(false);
    expect(outsideOwnTable("female", "feet", { scale: "US", size: "15" })).toBe(true);
    expect(outsideOwnTable(null, "top", { number: "42" })).toBe(false);
  });

  it("renders a Show all sizes button for female and male, collapsed by default", () => {
    const html = render({ initialOpen: "top", gender: "female" });
    expect(html).toMatch(/<button[^>]*aria-expanded="false"[^>]*>Show all sizes</);
    expect(html).not.toContain(">42<");
    expect(render({ initialOpen: "top", gender: "non-binary" })).not.toContain("Show all sizes");
    expect(render({ initialOpen: "top", gender: null })).not.toContain("Show all");
  });

  it("opens widened, with Show fewer sizes, when the stored value is only in the other table", () => {
    const html = render({ initialOpen: "top", gender: "female", value: { top: { number: "42" } } });
    expect(html).toMatch(/<button[^>]*aria-expanded="true"[^>]*>Show fewer sizes</);
    expect(html).toMatch(/<button[^>]*aria-pressed="true"[^>]*>(<[^>]*>)*42</);
    expect(html).toContain("EU men&#x27;s");
  });
});
