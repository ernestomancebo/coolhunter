import { describe, expect, it } from "vitest";
import { PanelFocus } from "@/lib/search-results-focus";

type Target = { name: string; isConnected: boolean; focus(): void };
const target = (name: string, isConnected = true): Target => ({
  name,
  isConnected,
  focus: () => {},
});

// The repo has no DOM test tooling (no jsdom or testing-library), so the mobile sheet's effect
// cannot be re-rendered here. The sheet's trap effect depends only on the provider's PanelFocus
// instance and controller, which never change identity; these tests pin PanelFocus's behaviour
// and that its methods are the same functions however often they are read.
describe("PanelFocus", () => {
  it("hands out one focus request per explicit open", () => {
    const focus = new PanelFocus<Target>(() => null);
    expect(focus.takeRequest()).toBe(false);
    focus.opened(target("button"), "s1");
    expect(focus.takeRequest()).toBe(true);
    expect(focus.takeRequest()).toBe(false);
  });

  it("keeps the same method identities, so effects depending on them run once", () => {
    const focus = new PanelFocus<Target>(() => null);
    const { takeRequest, returnTarget, opened } = focus;
    focus.opened(target("button"), "s1");
    expect(focus.takeRequest).toBe(takeRequest);
    expect(focus.returnTarget).toBe(returnTarget);
    expect(focus.opened).toBe(opened);
  });

  it("returns focus to the button that opened the search shown", () => {
    const composer = target("composer");
    const focus = new PanelFocus<Target>(() => composer);
    const button = target("button");
    focus.opened(button, "s1");
    expect(focus.returnTarget("s1")).toBe(button);
  });

  it("falls back to the composer for a panel that opened by itself", () => {
    const composer = target("composer");
    const focus = new PanelFocus<Target>(() => composer);
    expect(focus.returnTarget("s1")).toBe(composer);
    // an older button opened another search before this one opened by itself
    focus.opened(target("older"), "s0");
    expect(focus.returnTarget("s1")).toBe(composer);
    // the button left the page
    focus.opened(target("gone", false), "s1");
    expect(focus.returnTarget("s1")).toBe(composer);
    expect(focus.returnTarget(null)).toBe(composer);
  });
});
