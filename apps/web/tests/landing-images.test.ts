import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { LANDING_IMAGES } from "@/lib/landing-images";

describe("landing images", () => {
  it("has the twenty-two approved photos", () => expect(LANDING_IMAGES).toHaveLength(22));

  it.each(LANDING_IMAGES.map((image) => [image.src, image] as const))(
    "%s is complete and on disk",
    (_src, image) => {
      expect(existsSync(join(__dirname, "..", "public", image.src))).toBe(true);
      expect(image.source).toMatch(/^https:\/\/unsplash\.com\/photos\/[\w-]+$/);
      expect(image.photographer).not.toBe("");
      expect(image.position).toMatch(/^\d{1,3}% \d{1,3}%$/);
    },
  );

  it("uses each file once", () =>
    expect(new Set(LANDING_IMAGES.map((image) => image.src)).size).toBe(22));
});
