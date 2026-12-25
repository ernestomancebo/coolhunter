import { describe, expect, it } from "vitest";
import type { ProfileView } from "@/lib/profile";
import { starterPrompts } from "@/lib/starter-prompts";
import { profile } from "./profile-fixture";

const ALWAYS = ["Help me find a perfume I'd love.", "What can you help me with?"];

describe("starterPrompts", () => {
  it("gives an empty profile only the two always-prompts", () => {
    expect(starterPrompts(profile())).toEqual(ALWAYS);
  });

  it("puts the colour prompt first when colour is known", () => {
    const view = profile({
      colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
    });
    expect(starterPrompts(view)).toEqual(["Which colours suit me best?", ...ALWAYS]);
  });

  it("returns colour, fragrance and sizes first for a full profile", () => {
    const view = profile({
      gender: "female",
      sizes: [{ garment_class: "top", notation: "letter", value: "M" }],
      colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
      personal_style: {} as NonNullable<ProfileView["personal_style"]>,
      fragrance: {} as NonNullable<ProfileView["fragrance"]>,
    });
    expect(starterPrompts(view)).toEqual([
      "Which colours suit me best?",
      "Suggest a perfume like my favourites.",
      "Show me a jacket in my size.",
    ]);
  });

  it("offers the style prompt when only the style quiz is done", () => {
    const view = profile({ personal_style: {} as NonNullable<ProfileView["personal_style"]> });
    expect(starterPrompts(view)).toEqual(["Find me something that fits my style.", ...ALWAYS]);
  });

  it("never repeats a prompt", () => {
    const out = starterPrompts(profile());
    expect(new Set(out).size).toBe(out.length);
  });
});
