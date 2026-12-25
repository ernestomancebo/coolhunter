import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProfileProgressStrip } from "@/components/profile/profile-progress";
import { type ProfilePartKey, profileProgress } from "@/lib/profile-progress";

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

describe("ProfileProgressStrip", () => {
  it("says how many are done and links each missing part to its row", () => {
    const html = renderToStaticMarkup(
      createElement(ProfileProgressStrip, {
        progress: profileProgress({ ...all(true), colour: false }),
      }),
    );
    expect(html).toContain("5 of 6 done");
    expect(html).toContain('href="#profile-colour"');
    expect(html).not.toContain('href="#profile-style"');
    expect(html).toContain('aria-valuenow="5"');
  });

  it("goes quiet, with no to-do list, when complete", () => {
    const html = renderToStaticMarkup(
      createElement(ProfileProgressStrip, { progress: profileProgress(all(true)) }),
    );
    expect(html).toContain("Profile complete");
    expect(html).not.toContain("Still to do");
  });
});
