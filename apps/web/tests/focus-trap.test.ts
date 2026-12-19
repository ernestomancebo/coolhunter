import { describe, expect, it } from "vitest";
import { wrapFocus } from "@/lib/focus-trap";

describe("wrapFocus", () => {
  it("wraps Tab from the last to the first and Shift+Tab from the first to the last", () => {
    expect(wrapFocus(2, 3, false)).toBe(0);
    expect(wrapFocus(0, 3, true)).toBe(2);
  });
  it("leaves Tab inside the dialog alone", () => {
    expect(wrapFocus(0, 3, false)).toBeNull();
    expect(wrapFocus(2, 3, true)).toBeNull();
    expect(wrapFocus(1, 3, false)).toBeNull();
  });
  it("pulls focus in from outside the dialog and keeps it on a single control", () => {
    expect(wrapFocus(-1, 3, false)).toBe(0);
    expect(wrapFocus(-1, 3, true)).toBe(2);
    expect(wrapFocus(0, 1, false)).toBe(0);
    expect(wrapFocus(0, 1, true)).toBe(0);
  });
  it("has nothing to move to without controls", () => {
    expect(wrapFocus(-1, 0, false)).toBeNull();
  });
});
