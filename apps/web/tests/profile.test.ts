import { describe, expect, it, vi } from "vitest";
import {
  getProfile,
  ProblemError,
  parseProfile,
  parseStudyState,
  patchProfile,
  sendAnswers,
} from "@/lib/profile";

const profile = {
  gender: "female",
  sizes: [{ garment_class: "top", notation: "letter", value: "M" }],
  colour: { season: "Light Spring", palette: ["#fff"], neutrals: ["#000"] },
  country: "ES",
  currency: "EUR",
  joined_at: "2026-12-01T10:00:00Z",
  onboarding: {
    needed: false,
    onboarded: { outcome: "skipped", at: "2026-12-02T10:00:00Z" },
    incomplete: ["shopping"],
    signal: true,
  },
  personal_style: null,
  fragrance: null,
  scents: null,
};

const personalStyle = {
  affinities: [
    { archetype: "classic", percent: 50 },
    { archetype: "elegant", percent: 50 },
  ],
  primary: ["classic", "elegant"],
  secondary: [],
  liked: ["Timeless"],
  avoided: ["Loose and comfortable"],
  version: 1,
  confirmed_at: "2026-12-19T10:00:00Z",
};

const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": type } });

describe("parseProfile", () => {
  it("test_parse_profile_accepts_the_api_shape_and_refuses_others", () => {
    expect(parseProfile(profile)).toEqual(profile);
    const empty = {
      ...profile,
      gender: null,
      colour: null,
      country: null,
      currency: null,
      joined_at: null,
      sizes: [],
      personal_style: null,
      fragrance: null,
      scents: null,
      onboarding: { needed: true, onboarded: null, incomplete: ["gender", "sizes"], signal: false },
    };
    expect(parseProfile(empty)).toEqual(empty);
    expect(() => parseProfile(null)).toThrow();
    expect(() => parseProfile({ ...profile, gender: "x" })).toThrow();
    expect(() => parseProfile({ ...profile, sizes: [{ garment_class: "top" }] })).toThrow();
    expect(() =>
      parseProfile({ ...profile, onboarding: { ...profile.onboarding, incomplete: ["nope"] } }),
    ).toThrow();
    expect(() => parseProfile({ ...profile, onboarding: undefined })).toThrow();
  });
});

describe("parseProfile personal_style", () => {
  it("test_personal_style_reads_null_when_absent_and_a_value_when_present", () => {
    const without: Record<string, unknown> = { ...profile };
    delete without.personal_style;
    expect(parseProfile(without).personal_style).toBeNull();
    expect(parseProfile({ ...profile, personal_style: personalStyle }).personal_style).toEqual(
      personalStyle,
    );
    expect(() =>
      parseProfile({ ...profile, personal_style: { ...personalStyle, version: "1" } }),
    ).toThrow();
    expect(() =>
      parseProfile({ ...profile, personal_style: { ...personalStyle, confirmed_at: undefined } }),
    ).toThrow();
  });
});

describe("parseProfile and a profile from before clothing preferences were dropped", () => {
  it("ignores clothing_preferences an older API still sends", () => {
    const view = parseProfile({
      ...profile,
      clothing_preferences: { department: "womens", department_confirmed_at: "t", choices: [] },
    });
    expect(view).not.toHaveProperty("clothing_preferences");
    expect(view.country).toBe("ES");
  });
});

describe("parseStudyState", () => {
  it("accepts the state and refuses others", () => {
    const state = {
      step: "playback",
      season: "Light Spring",
      palette: ["#fff"],
      neutrals: [],
      white_reference: true,
      confirmed: false,
    };
    expect(parseStudyState(state)).toEqual(state);
    expect(
      parseStudyState({
        step: null,
        season: null,
        palette: [],
        neutrals: [],
        white_reference: null,
        confirmed: false,
      }).step,
    ).toBeNull();
    expect(() => parseStudyState({ ...state, step: "other" })).toThrow();
    expect(() => parseStudyState({ ...state, confirmed: "yes" })).toThrow();
    expect(() => parseStudyState("x")).toThrow();
  });
});

describe("client", () => {
  it("sends the request to the app's own route", async () => {
    const fetchImpl = vi.fn(async () => json(profile));
    await expect(patchProfile({ gender: "female" }, fetchImpl)).resolves.toEqual(profile);
    expect(fetchImpl).toHaveBeenCalledWith(
      "/api/profile",
      expect.objectContaining({
        method: "PATCH",
        credentials: "same-origin",
        body: JSON.stringify({ gender: "female" }),
      }),
    );
    await sendAnswers(
      "gold",
      "tan",
      vi.fn(async () =>
        json({
          step: null,
          season: null,
          palette: [],
          neutrals: [],
          white_reference: null,
          confirmed: false,
        }),
      ),
    );
  });

  it("test_problem_responses_become_problem_errors_with_their_slug", async () => {
    const fetchImpl = async () =>
      json({ type: "study-not-ready", title: "x", status: 409 }, 409, "application/problem+json");
    const error = await getProfile(fetchImpl).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ProblemError);
    expect(error).toMatchObject({ slug: "study-not-ready", status: 409 });
    const plain = await getProfile(async () => new Response("boom", { status: 502 })).catch(
      (e: unknown) => e,
    );
    expect(plain).toMatchObject({ slug: "unknown", status: 502 });
  });
});
