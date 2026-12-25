import { describe, expect, it } from "vitest";
import { SIDEBAR_COOKIE, isCollapsed, sidebarCookie } from "@/lib/sidebar";

describe("isCollapsed", () => {
  it("is true only for the collapsed value", () => {
    expect(isCollapsed("collapsed")).toBe(true);
    for (const v of [undefined, "", "open", "garbage", "Collapsed"])
      expect(isCollapsed(v)).toBe(false);
  });
});

describe("sidebarCookie", () => {
  it("writes the collapsed state for the whole site, for a year", () => {
    expect(SIDEBAR_COOKIE).toBe("sidebar");
    expect(sidebarCookie(true)).toBe("sidebar=collapsed; path=/; max-age=31536000; samesite=lax");
    expect(sidebarCookie(false)).toContain("sidebar=open");
    expect(isCollapsed(sidebarCookie(true).split(";")[0]!.split("=")[1])).toBe(true);
  });
});
