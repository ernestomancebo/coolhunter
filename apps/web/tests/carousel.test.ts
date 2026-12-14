import { describe, expect, it } from "vitest";
import { isMoving, nextSlide, showsPauseButton, SLIDE_MS } from "@/lib/carousel";

const MOVING = { paused: false, reducedMotion: false, pageVisible: true, count: 10 };

describe("carousel", () => {
  it("changes slide every six seconds", () => expect(SLIDE_MS).toBe(6000));

  it("moves when nothing asks it to rest", () => expect(isMoving(MOVING)).toBe(true));

  it.each([
    ["paused by the visitor", { paused: true }],
    ["reduced motion", { reducedMotion: true }],
    ["a hidden tab", { pageVisible: false }],
    ["a single slide", { count: 1 }],
    ["no slides", { count: 0 }],
  ])("rests for %s", (_why, change) => expect(isMoving({ ...MOVING, ...change })).toBe(false));

  it("wraps to the first slide", () => {
    expect(nextSlide(0, 10)).toBe(1);
    expect(nextSlide(9, 10)).toBe(0);
    expect(nextSlide(0, 0)).toBe(0);
  });

  it("offers a pause button only when the carousel can move", () => {
    expect(showsPauseButton(false, 10)).toBe(true);
    expect(showsPauseButton(true, 10)).toBe(false);
    expect(showsPauseButton(false, 1)).toBe(false);
  });
});
