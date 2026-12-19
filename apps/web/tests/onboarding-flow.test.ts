import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { OnboardingScreen } from "@/components/onboarding/onboarding-screen";
import type { FlowState } from "@/lib/onboarding-controller";
import type { OnboardingStep } from "@/lib/profile";
import { fromProfile } from "@/lib/sizes";
import { profile } from "./profile-fixture";

const noop = () => {};
const actions = {
  pickGender: noop,
  setSizes: noop,
  setLocation: noop,
  next: noop,
  back: noop,
  skip: noop,
};

function render(step: OnboardingStep, over: Partial<FlowState> = {}) {
  const p = profile();
  const state: FlowState = {
    step,
    direction: 1,
    profile: p,
    sizes: fromProfile(p.sizes),
    error: null,
    recording: null,
    notice: null,
    ...over,
  };
  return renderToStaticMarkup(
    createElement(OnboardingScreen, {
      state,
      actions,
      colour: createElement("p", null, "colour slot"),
    }),
  );
}

const STEPS: [OnboardingStep, string, number][] = [
  ["gender", "Which describes you best?", 25],
  ["sizes", "Gear up", 50],
  ["colour", "Find your colours", 75],
  ["shopping", "Where are you shopping from?", 100],
];

describe("onboarding screen", () => {
  for (const [step, heading, value] of STEPS) {
    it(`renders the ${step} step with its heading, progress and Skip`, () => {
      const html = render(step);
      expect(html).toContain(heading);
      expect(html).toMatch(new RegExp(`role="progressbar"[^>]*aria-valuenow="${value}"`));
      expect(html).toContain("Skip to dashboard");
    });
  }

  it("disables Back on the first step only and keeps Next enabled", () => {
    const first = render("gender");
    expect(first).toMatch(/<button[^>]*disabled=""[^>]*>Back</);
    expect(first).not.toMatch(/<button[^>]*disabled=""[^>]*>Next</);
    expect(render("sizes")).not.toMatch(/<button[^>]*disabled=""[^>]*>Back</);
  });

  it("offers Finish on the last step and still never disables it", () => {
    const html = render("shopping");
    expect(html).toMatch(/<button[^>]*>Finish</);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>Finish</);
  });

  it("mounts the colour slot on the colour step", () => {
    expect(render("colour")).toContain("colour slot");
    expect(render("gender")).not.toContain("colour slot");
  });

  it("never says ship and shows no emoji", () => {
    for (const [step] of STEPS) {
      const html = render(step);
      expect(html.toLowerCase()).not.toContain("ship");
      expect(html).not.toMatch(/\p{Extended_Pictographic}/u);
    }
  });

  it("shows the ready notice as a status message", () => {
    const html = render("shopping", { recording: "completed", notice: "Your profile is ready" });
    expect(html).toMatch(/role="status"[^>]*>[^<]*Your profile is ready/);
    expect(render("shopping")).not.toContain("Your profile is ready");
  });

  it("shows an error as an alert and disables Skip while recording", () => {
    expect(render("gender", { error: "Could not save." })).toMatch(
      /role="alert"[^>]*>Could not save\./,
    );
    expect(render("gender", { recording: "skipped" })).toMatch(
      /<button[^>]*disabled=""[^>]*>Skip to dashboard</,
    );
  });
});
