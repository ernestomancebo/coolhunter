import { describe, expect, it } from "vitest";
import {
  autoAdvance,
  firstStep,
  isComplete,
  mayStayOnOnboarding,
  nextStep,
  shouldOnboard,
} from "@/lib/onboarding";
import type { SizeView } from "@/lib/profile";
import { profile } from "./profile-fixture";

const size = (garment_class: string, value = "M"): SizeView => ({
  garment_class,
  notation: "letter",
  value,
});
const THREE = [size("outer"), size("top"), size("pants")];
const FOUR: SizeView[] = [
  ...THREE,
  { garment_class: "footwear", notation: "number", value: "EU 43" },
];
const colour = { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] };

describe("autoAdvance", () => {
  it("advances when a gender is picked on an empty profile", () => {
    expect(autoAdvance("gender", profile(), profile({ gender: "male" }))).toBe(true);
  });

  it("does not advance when the step was already complete before the pick", () => {
    const set = profile({ gender: "female" });
    expect(autoAdvance("gender", set, profile({ gender: "male" }))).toBe(false);
    expect(autoAdvance("gender", set, set)).toBe(false);
  });

  it("does not advance without a pick that completes the step", () => {
    expect(autoAdvance("gender", profile(), profile())).toBe(false);
  });

  it("advances sizes only when the fourth class gets a value", () => {
    expect(autoAdvance("sizes", profile(), profile({ sizes: THREE }))).toBe(false);
    expect(autoAdvance("sizes", profile({ sizes: THREE }), profile({ sizes: FOUR }))).toBe(true);
    expect(
      autoAdvance(
        "sizes",
        profile({ sizes: FOUR }),
        profile({ sizes: [...FOUR, size("top", "L")] }),
      ),
    ).toBe(false);
  });

  it("advances colour when the season is confirmed, not when it was already", () => {
    expect(autoAdvance("colour", profile(), profile({ colour }))).toBe(true);
    expect(autoAdvance("colour", profile({ colour }), profile({ colour }))).toBe(false);
  });

  it("advances shopping only when country and currency are both set", () => {
    expect(autoAdvance("shopping", profile(), profile({ country: "DE" }))).toBe(false);
    expect(autoAdvance("shopping", profile(), profile({ currency: "EUR" }))).toBe(false);
    expect(autoAdvance("shopping", profile(), profile({ country: "DE", currency: "EUR" }))).toBe(
      true,
    );
    expect(
      autoAdvance(
        "shopping",
        profile({ country: "DE", currency: "EUR" }),
        profile({ country: "FR", currency: "EUR" }),
      ),
    ).toBe(false);
  });
});

describe("isComplete", () => {
  it("reads each step's facts", () => {
    expect(isComplete("gender", profile({ gender: "male" }))).toBe(true);
    expect(isComplete("sizes", profile({ sizes: THREE }))).toBe(false);
    expect(isComplete("colour", profile({ colour }))).toBe(true);
    expect(isComplete("shopping", profile())).toBe(false);
  });
});

describe("nextStep", () => {
  it("walks the four steps in order and stops at the ends", () => {
    expect(nextStep("gender", 1)).toBe("sizes");
    expect(nextStep("sizes", 1)).toBe("colour");
    expect(nextStep("colour", 1)).toBe("shopping");
    expect(nextStep("shopping", 1)).toBeNull();
    expect(nextStep("shopping", -1)).toBe("colour");
    expect(nextStep("gender", -1)).toBeNull();
  });
});

describe("firstStep", () => {
  it("resumes at the first incomplete step, gender when none is listed", () => {
    expect(
      firstStep(
        profile({
          onboarding: {
            needed: true,
            onboarded: null,
            incomplete: ["colour", "shopping"],
            signal: false,
          },
        }),
      ),
    ).toBe("colour");
    expect(
      firstStep(
        profile({
          currency: "EUR",
          onboarding: { needed: true, onboarded: null, incomplete: [], signal: false },
        }),
      ),
    ).toBe("gender");
  });

  it("lands on shopping when a country is set but the currency is missing", () => {
    const view = profile({
      country: "DE",
      currency: null,
      onboarding: { needed: true, onboarded: null, incomplete: [], signal: false },
    });
    expect(firstStep(view)).toBe("shopping");
    expect(firstStep({ ...view, onboarding: { ...view.onboarding, incomplete: ["colour"] } })).toBe(
      "colour",
    );
  });
});

describe("shouldOnboard", () => {
  it("redirects when onboarding is needed", () => {
    expect(shouldOnboard(profile())).toBe(true);
  });

  it("never redirects a user with an onboarded record", () => {
    const onboarded = { outcome: "skipped" as const, at: "2026-12-18T10:00:00Z" };
    expect(
      shouldOnboard(
        profile({ onboarding: { needed: true, onboarded, incomplete: [], signal: false } }),
      ),
    ).toBe(false);
    expect(
      shouldOnboard(
        profile({ onboarding: { needed: false, onboarded, incomplete: [], signal: true } }),
      ),
    ).toBe(false);
  });

  it("fails open when the profile could not be read", () => {
    expect(shouldOnboard(null)).toBe(false);
  });

  it("does not redirect when onboarding is not needed", () => {
    expect(
      shouldOnboard(
        profile({ onboarding: { needed: false, onboarded: null, incomplete: [], signal: false } }),
      ),
    ).toBe(false);
  });
});

describe("mayStayOnOnboarding", () => {
  const record = { outcome: "completed" as const, at: "2026-12-18T10:00:00Z" };

  it("keeps a mid-flow user with facts and no record in the flow", () => {
    const mid = profile({
      gender: "male",
      onboarding: {
        needed: false,
        onboarded: null,
        incomplete: ["sizes", "colour", "shopping"],
        signal: false,
      },
    });
    expect(mayStayOnOnboarding(mid)).toBe(true);
  });

  it("sends anyone with an onboarded record to the dashboard", () => {
    expect(
      mayStayOnOnboarding(
        profile({
          onboarding: { needed: false, onboarded: record, incomplete: [], signal: false },
        }),
      ),
    ).toBe(false);
  });

  it("sends an unreadable profile to the dashboard", () => {
    expect(mayStayOnOnboarding(null)).toBe(false);
  });
});
