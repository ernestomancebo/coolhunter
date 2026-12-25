import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProfileProgressStrip } from "@/components/profile/profile-progress";
import type { ProfileView } from "@/lib/profile";
import { genderLabel, locationSummary, sizesSummary } from "@/lib/profile-summary";
import {
  type ProfilePartKey,
  nextMove,
  partHref,
  profileDone,
  profileProgress,
  progressFor,
} from "@/lib/profile-progress";
import { fromProfile } from "@/lib/sizes";
import { profile } from "./profile-fixture";

const all = (done: boolean): Record<ProfilePartKey, boolean> => ({
  gender: done,
  sizes: done,
  colour: done,
  style: done,
  fragrance: done,
  location: done,
});

describe("profileProgress", () => {
  it("counts what is done and lists every part", () => {
    const progress = profileProgress({ ...all(false), gender: true, sizes: true });
    expect(progress).toMatchObject({ done: 2, total: 6, complete: false });
    expect(progress.parts.filter((p) => !p.done).map((p) => p.key)).toEqual([
      "colour",
      "style",
      "fragrance",
      "location",
    ]);
  });

  it("is complete only when all six are done", () => {
    expect(profileProgress(all(true)).complete).toBe(true);
    expect(profileProgress({ ...all(true), style: false }).complete).toBe(false);
  });
});

const full = () =>
  profile({
    gender: "female",
    sizes: [{ garment_class: "top", notation: "letter", value: "M" }],
    colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
    country: "ES",
    currency: "EUR",
    personal_style: {} as NonNullable<ProfileView["personal_style"]>,
    fragrance: {} as NonNullable<ProfileView["fragrance"]>,
  });

// What ProfileBody computed inline before the helper existed.
const oldInline = (view: ProfileView) =>
  profileProgress({
    gender: genderLabel(view.gender) !== null,
    sizes: sizesSummary(fromProfile(view.sizes)) !== null,
    colour: view.colour !== null,
    style: view.personal_style !== null,
    fragrance: view.fragrance !== null,
    location: locationSummary(view.country, view.currency) !== null,
  });

describe("profileDone", () => {
  it("is all false for a new profile", () => {
    expect(profileDone(profile())).toEqual(all(false));
  });

  it("marks gender, sizes, colour and location from the facts", () => {
    const view = full();
    expect(profileDone({ ...view, personal_style: null, fragrance: null })).toEqual({
      ...all(false),
      gender: true,
      sizes: true,
      colour: true,
      location: true,
    });
  });
});

describe("progressFor", () => {
  it("is complete for a fully filled profile", () => {
    expect(progressFor(full()).complete).toBe(true);
  });

  it("matches the old inline map for an empty, a partial and a full profile", () => {
    const partial = { ...full(), colour: null, fragrance: null, country: null };
    for (const view of [profile(), partial, full()]) {
      expect(progressFor(view)).toEqual(oldInline(view));
    }
  });
});

describe("ProfileProgressStrip", () => {
  it("says how many are done and links each missing part to its row", () => {
    const html = renderToStaticMarkup(
      createElement(ProfileProgressStrip, {
        progress: profileProgress({ ...all(true), colour: false }),
      }),
    );
    expect(html).toContain("Your profile · 5 of 6");
    expect(html).toContain('href="#profile-colour"');
    expect(html).not.toContain('href="#profile-style"');
    expect(html).toContain('aria-valuenow="5"');
  });

  it("links Next to the first undone part and is absent when complete", () => {
    const progress = profileProgress({ ...all(true), colour: false, style: false });
    const next = nextMove(progress)!;
    const html = renderToStaticMarkup(createElement(ProfileProgressStrip, { progress }));
    expect(html).toContain(`href="#${next.anchor}"`);
    expect(html).toMatch(
      new RegExp(`<a[^>]*href="#${next.anchor}"[^>]*>Next: (<!-- -->)?${next.label}</a>`),
    );
    const done = renderToStaticMarkup(
      createElement(ProfileProgressStrip, { progress: profileProgress(all(true)) }),
    );
    expect(done).not.toContain("Next:");
  });

  it("goes quiet, with no to-do list, when complete", () => {
    const html = renderToStaticMarkup(
      createElement(ProfileProgressStrip, { progress: profileProgress(all(true)) }),
    );
    expect(html).toContain("Your profile · complete");
    expect(html).not.toContain("Still to do");
  });
});

describe("partHref", () => {
  it("sends the quizzes to their pages and the rest to a profile anchor", () => {
    expect(partHref("style")).toBe("/profile/style-quiz");
    expect(partHref("fragrance")).toBe("/profile/fragrance-quiz");
    expect(partHref("gender")).toBe("/profile#profile-gender");
    expect(partHref("sizes")).toBe("/profile#profile-sizes");
    expect(partHref("colour")).toBe("/profile#profile-colour");
    expect(partHref("location")).toBe("/profile#profile-location");
  });
});

describe("nextMove", () => {
  it("is the first part not done", () => {
    expect(nextMove(profileProgress({ ...all(true), colour: false, style: false }))?.key).toBe(
      "colour",
    );
    expect(nextMove(profileProgress(all(false)))?.key).toBe("gender");
  });

  it("is null when complete", () => {
    expect(nextMove(profileProgress(all(true)))).toBeNull();
  });
});
