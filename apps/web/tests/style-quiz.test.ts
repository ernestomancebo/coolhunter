import { describe, expect, it, vi } from "vitest";
import { ProblemError } from "@/lib/profile";
import { parseQuizDefinition, parseStyleResult, styleQuizApi, toWire } from "@/lib/style-quiz";

const definition = {
  version: 1,
  questions: [
    {
      id: "appearance",
      prompt: "Pick",
      required: true,
      min_choices: 1,
      max_choices: 3,
      options: [
        { id: "relaxed", label: "Relaxed", archetype: "sporty" },
        { id: "none", label: "None of these", archetype: null },
      ],
    },
  ],
};

const result = {
  affinities: [{ archetype: "sporty", percent: 100 }],
  primary: ["sporty"],
  secondary: [],
  liked: ["Relaxed"],
  avoided: [],
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("parseQuizDefinition", () => {
  it("test_definition_accepts_the_api_shape_and_refuses_others", () => {
    expect(parseQuizDefinition(definition)).toEqual(definition);
    expect(() => parseQuizDefinition(null)).toThrow();
    expect(() => parseQuizDefinition({ ...definition, questions: "x" })).toThrow();
    const bad = structuredClone(definition);
    // biome-ignore lint/style/noNonNullAssertion: fixture shape is known
    bad.questions[0]!.options[0]!.archetype = "goth";
    expect(() => parseQuizDefinition(bad)).toThrow();
  });
});

describe("parseStyleResult", () => {
  it("test_style_result_accepts_the_api_shape_and_refuses_others", () => {
    expect(parseStyleResult(result)).toEqual(result);
    expect(() =>
      parseStyleResult({ ...result, affinities: [{ archetype: "goth", percent: 1 }] }),
    ).toThrow();
    expect(() => parseStyleResult({ ...result, affinities: [{ archetype: "sporty" }] })).toThrow();
    expect(() => parseStyleResult({ ...result, primary: "sporty" })).toThrow();
  });
});

describe("toWire", () => {
  it("test_to_wire_snake_cases_ids", () => {
    expect(toWire({ appearance: ["relaxed"], silhouette: [] })).toEqual({
      answers: [
        { question_id: "appearance", option_ids: ["relaxed"] },
        { question_id: "silhouette", option_ids: [] },
      ],
    });
  });
});

describe("styleQuizApi", () => {
  it("test_client_calls_the_app_routes", async () => {
    const f = vi.fn(async () => json(definition));
    await expect(styleQuizApi.definition(f)).resolves.toEqual(definition);
    expect(f).toHaveBeenCalledWith(
      "/api/profile/style-quiz",
      expect.objectContaining({ method: "GET", credentials: "same-origin" }),
    );

    const p = vi.fn(async () => json(result));
    await expect(styleQuizApi.preview({ a: ["x"] }, p)).resolves.toEqual(result);
    expect(p).toHaveBeenCalledWith(
      "/api/profile/style-quiz/preview",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ answers: [{ question_id: "a", option_ids: ["x"] }] }),
      }),
    );

    const view = { ...result, version: 1, confirmed_at: "2026-12-19T10:00:00Z" };
    const c = vi.fn(async () => json(view));
    await expect(styleQuizApi.confirm({ a: ["x"] }, c)).resolves.toEqual(view);
    expect(c).toHaveBeenCalledWith(
      "/api/profile/style-quiz",
      expect.objectContaining({ method: "PUT" }),
    );

    const d = vi.fn(async () => new Response(null, { status: 204 }));
    await expect(styleQuizApi.clear(d)).resolves.toBeUndefined();
    expect(d).toHaveBeenCalledWith(
      "/api/profile/style-quiz",
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("test_problem_responses_become_problem_errors", async () => {
    const f = async () => json({ type: "invalid-style-quiz" }, 422);
    await expect(styleQuizApi.preview({}, f)).rejects.toEqual(
      new ProblemError("invalid-style-quiz", 422),
    );
  });
});
