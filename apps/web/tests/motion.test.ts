import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MotionProvider } from "@/components/motion-provider";
import { staggerDelay, transitions, variants } from "@/lib/motion";

const MAX_SECONDS = 0.4;

describe("motion presets", () => {
  it.each(Object.entries(transitions))(
    "%s transition lasts at most four tenths of a second",
    (_name, transition) => {
      const t = transition as { duration?: number; visualDuration?: number };
      const seconds = t.duration ?? t.visualDuration;
      expect(seconds).toBeTypeOf("number");
      expect(seconds as number).toBeGreaterThan(0);
      expect(seconds as number).toBeLessThanOrEqual(MAX_SECONDS);
    },
  );

  it("every transition lasts at most four tenths of a second", () => {
    expect(Object.keys(transitions).sort()).toEqual(["card", "dialog", "picker", "row", "step"]);
  });

  it("stagger delay grows then caps at four tenths", () => {
    expect(staggerDelay(0)).toBe(0);
    expect(staggerDelay(1)).toBeCloseTo(0.04);
    expect(staggerDelay(5)).toBeCloseTo(0.2);
    expect(staggerDelay(10)).toBeCloseTo(0.4);
    expect(staggerDelay(50)).toBe(0.4);
  });

  it("the provider renders its children", () => {
    const html = renderToStaticMarkup(
      createElement(MotionProvider, null, createElement("p", null, "hello motion")),
    );
    expect(html).toContain("hello motion");
  });

  it("step variants cover enter, center and exit", () => {
    expect(Object.keys(variants.step).sort()).toEqual(["center", "enter", "exit"]);
    expect(Object.keys(variants.reveal).sort()).toEqual(["hidden", "show"]);
  });

  it("picker variants open from zero width", () => {
    expect(variants.picker.closed).toMatchObject({ width: 0, opacity: 0 });
    expect(variants.picker.open).toMatchObject({ width: "auto", opacity: 1 });
  });
});
